"""Offline regression checks for the lab's security and versioned-bucket cleanup."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from check_cleanup_steps import CfnLoader, check
import yaml

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'aws/cloudtrail-s3-logging-lab'
spec = importlib.util.spec_from_file_location('empty_lab_bucket', LAB / 'empty-bucket.py')
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)
render_spec = importlib.util.spec_from_file_location('render_lab_diagram', LAB / 'render-diagram.py')
renderer = importlib.util.module_from_spec(render_spec)
render_spec.loader.exec_module(renderer)


class CloudTrailLabTest(unittest.TestCase):
    def test_encryption_and_management_event_scope(self):
        template = yaml.load((LAB / 'template.yaml').read_text(), Loader=CfnLoader)
        resources = template['Resources']
        bucket = resources['LogBucket']['Properties']
        self.assertEqual(bucket['VersioningConfiguration']['Status'], 'Enabled')
        self.assertEqual(set(bucket['PublicAccessBlockConfiguration'].values()), {'true'})
        encryption = bucket['BucketEncryption']['ServerSideEncryptionConfiguration'][0]
        self.assertEqual(encryption['ServerSideEncryptionByDefault']['SSEAlgorithm'], 'aws:kms')
        self.assertEqual(encryption['ServerSideEncryptionByDefault']['KMSMasterKeyID'],
                         {'!GetAtt': 'LogKey.Arn'})
        lifecycle = bucket['LifecycleConfiguration']['Rules']
        self.assertEqual(lifecycle[0]['ExpirationInDays'], '30')
        self.assertEqual(lifecycle[0]['NoncurrentVersionExpiration']['NoncurrentDays'], '7')
        self.assertEqual(lifecycle[1]['ExpiredObjectDeleteMarker'], 'true')
        trail = resources['Trail']['Properties']
        self.assertEqual(trail['KMSKeyId'], {'!GetAtt': 'LogKey.Arn'})
        self.assertEqual(trail['EnableLogFileValidation'], 'true')
        self.assertEqual(trail['EventSelectors'][0]['ReadWriteType'], 'All')
        self.assertEqual(trail['EventSelectors'][0]['IncludeManagementEvents'], 'true')
        for resource_name, policy_name in [('LogKey', 'KeyPolicy'), ('LogBucketPolicy', 'PolicyDocument')]:
            statements = resources[resource_name]['Properties'][policy_name]['Statement']
            grants = [s for s in statements if s.get('Principal') == {'Service': 'cloudtrail.amazonaws.com'}]
            self.assertTrue(grants)
            for statement in grants:
                self.assertIn('aws:SourceArn', statement['Condition']['StringEquals'])

    def test_multiple_pages_versions_markers_and_multipart(self):
        first = {'Versions': [{'Key': 'log', 'VersionId': str(i)} for i in range(1000)]}
        second = {'Versions': [{'Key': 'log', 'VersionId': 'old'}],
                  'DeleteMarkers': [{'Key': 'log', 'VersionId': 'marker'}]}
        call = Mock(side_effect=[first, {}, second, {}, {},
                                 {'Uploads': [{'Key': 'part', 'UploadId': 'upload'}]}, {}, {}])
        cleanup.empty_bucket(call, 'lab-bucket', 'owner')
        deletes = [c.args for c in call.call_args_list if c.args[1] == 'delete-objects']
        self.assertEqual(len(json.loads(deletes[0][-1])['Objects']), 1000)
        self.assertEqual(json.loads(deletes[1][-1])['Objects'], [
            {'Key': 'log', 'VersionId': 'old'}, {'Key': 'log', 'VersionId': 'marker'}])
        self.assertTrue(any(c.args[1] == 'abort-multipart-upload' for c in call.call_args_list))

    def test_partial_delete_error_stops(self):
        call = Mock(side_effect=[{'Versions': [{'Key': 'log', 'VersionId': 'v'}]},
                                 {'Errors': [{'Code': 'AccessDenied'}]}])
        with self.assertRaisesRegex(RuntimeError, 'AccessDenied'):
            cleanup.empty_bucket(call, 'lab-bucket', 'owner')
        self.assertEqual(call.call_count, 2)

    def test_confirmation_and_logging_guards(self):
        outputs = [{'OutputKey': 'BucketName', 'OutputValue': 'lab-bucket'},
                   {'OutputKey': 'TrailArn', 'OutputValue': 'lab-trail'}]
        for confirmation, logging, expected_calls, message in [
            ('wrong-bucket', False, 2, 'does not match'),
            ('lab-bucket', True, 3, 'Stop logging'),
        ]:
            with self.subTest(confirmation=confirmation, logging=logging):
                argv = ['empty-bucket.py', '--profile', 'training', '--region', 'ap-northeast-1',
                        '--stack-name', 'lab', '--confirm-bucket', confirmation]
                responses = [{'Account': 'owner'}, {'Stacks': [{'Outputs': outputs}]},
                             {'IsLogging': logging}]
                with patch('sys.argv', argv), patch.object(cleanup, 'aws', side_effect=responses) as api:
                    with self.assertRaisesRegex(RuntimeError, message):
                        cleanup.main()
                self.assertEqual(api.call_count, expected_calls)

    def test_cleanup_coverage_and_diagram(self):
        candidates, warnings, _, count = check(LAB)
        self.assertEqual(count, 1)
        self.assertEqual(candidates, [])
        self.assertEqual(warnings, [])
        diagram = ET.parse(LAB / 'architecture.drawio')
        self.assertGreater(len(diagram.findall('.//mxCell')), 10)
        svg = ET.parse(LAB / 'architecture.svg')
        ns = {'svg': 'http://www.w3.org/2000/svg'}
        self.assertEqual(svg.getroot().tag, '{http://www.w3.org/2000/svg}svg')
        self.assertEqual(len(svg.findall('.//svg:g[@class="edge"]', ns)), 3)
        self.assertIn('AWS CloudTrail', ''.join(svg.getroot().itertext()))
        readme = (LAB / 'README.md').read_text()
        self.assertIn('](architecture.svg)', readme)
        self.assertNotIn('](architecture.png)', readme)
        for path in LAB.iterdir():
            if path.suffix in {'.md', '.yaml', '.py', '.drawio'}:
                self.assertNotRegex(path.read_text(), r'(?<!\d)\d{12}(?!\d)')

    def test_renderer_defaults_to_text_and_supports_local_png(self):
        for args, expected_format in [([], 'svg'), (['--format', 'png'], 'png')]:
            with self.subTest(format=expected_format):
                with patch('sys.argv', ['render-diagram.py', *args]), \
                        patch.object(renderer.subprocess, 'run') as run:
                    renderer.main()
                command = run.call_args.args[0]
                self.assertIn(f'-T{expected_format}', command)
                self.assertEqual(command[-1], str(LAB / f'architecture.{expected_format}'))
                self.assertIn('AWS CloudTrail', run.call_args.kwargs['input'])
                self.assertTrue(run.call_args.kwargs['check'])


if __name__ == '__main__':
    unittest.main()
