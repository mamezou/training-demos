"""Offline regression checks for the lab's security and versioned-bucket cleanup."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import unicodedata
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
SVG = '{http://www.w3.org/2000/svg}'
DIAGRAM_NODES = ('boundary', 'user', 'trail', 'bucket', 'kms')
DIAGRAM_EDGES = ('api', 'delivery', 'key')


def text_box(text, group):
    """Estimate a text box generously: full-width glyphs are 1 em, others 0.65 em."""
    size = float(group.get('font-size').removesuffix('px'))
    width = size * sum(1 if unicodedata.east_asian_width(c) in 'WFA' else 0.65 for c in text.text)
    x, y = float(text.get('x')), float(text.get('y'))
    left = {'start': x, 'middle': x - width / 2, 'end': x - width}[group.get('text-anchor')]
    return left, y - size, left + width, y + size * 0.3


def rect_box(rect):
    x, y, width, height = (float(rect.get(k)) for k in ('x', 'y', 'width', 'height'))
    return x, y, x + width, y + height


def path_points(path):
    return [(float(x), float(y)) for x, y in re.findall(r'[ML] ([\d.-]+) ([\d.-]+)', path.get('d'))]


def inside(inner, outer):
    return (inner[0] >= outer[0] and inner[1] >= outer[1]
            and inner[2] <= outer[2] and inner[3] <= outer[3])


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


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
        # Global service events only reach multi-Region trails or trails in us-east-1.
        self.assertEqual(trail['IsMultiRegionTrail'], 'false')
        self.assertEqual(trail['IncludeGlobalServiceEvents'], 'false')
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

    def test_stack_without_outputs_stops_before_deleting(self):
        argv = ['empty-bucket.py', '--profile', 'training', '--region', 'ap-northeast-1',
                '--stack-name', 'lab', '--confirm-bucket', 'lab-bucket']
        for stack in ({'StackStatus': 'ROLLBACK_FAILED'},
                      {'StackStatus': 'ROLLBACK_FAILED', 'Outputs': None},
                      {'StackStatus': 'ROLLBACK_FAILED', 'Outputs': []}):
            with self.subTest(stack=stack):
                responses = [{'Account': 'owner'}, {'Stacks': [stack]}]
                with patch('sys.argv', argv), patch.object(cleanup, 'aws', side_effect=responses) as api:
                    with self.assertRaisesRegex(RuntimeError, 'ROLLBACK_FAILED.*BucketName, TrailArn'):
                        cleanup.main()
                self.assertEqual(api.call_count, 2)

    def test_cli_failure_prints_stderr(self):
        failed = subprocess.CompletedProcess([], 254, stdout='', stderr='Stack lab does not exist\n')
        stderr = io.StringIO()
        with patch.object(cleanup.subprocess, 'run', return_value=failed), \
                contextlib.redirect_stderr(stderr), \
                self.assertRaisesRegex(RuntimeError, 'cloudformation describe-stacks failed .*254'):
            cleanup.aws('training', 'ap-northeast-1', 'cloudformation', 'describe-stacks',
                        '--stack-name', 'lab')
        self.assertIn('Stack lab does not exist', stderr.getvalue())

    def test_deletion_steps_work_in_a_new_terminal(self):
        deletion = (LAB / 'README.md').read_text().split('\n## 削除手順\n', 1)[1].split('\n## ', 1)[0]
        preparation, rest = deletion.split('aws cloudtrail stop-logging', 1)
        for text in ('export AWS_PROFILE=', 'export AWS_REGION=', 'export AWS_DEFAULT_REGION=',
                     'export STACK=', '東京以外のリージョン', 'aws cloudformation describe-stacks',
                     'BUCKET=$(', 'TRAIL=$(', 'KEY_ID=$(', '中断'):
            with self.subTest(text=text):
                self.assertIn(text, preparation)
        after_delete = rest.split('aws cloudformation wait stack-delete-complete', 1)[1]
        for text in ('aws cloudformation describe-stacks', 'aws s3api head-bucket',
                     'aws cloudtrail get-trail ', 'aws kms describe-key'):
            with self.subTest(text=text):
                self.assertIn(text, after_delete)

    def test_missing_outputs_are_reported_before_deletion(self):
        readme = (LAB / 'README.md').read_text()
        blocks = re.findall(r'^( *)```bash\n(.*?)^ *```', readme, re.S | re.M)
        block = next(body for _, body in blocks if 'unset OUTPUTS' in body)
        output = [{'OutputKey': key, 'OutputValue': value} for key, value in
                  (('BucketName', 'lab-bucket'), ('TrailArn', 'lab-trail'), ('KeyId', 'lab-key'))]
        for outputs, stopped in ((output, False), (output[:2], True), (None, True), ('', True)):
            with self.subTest(outputs=outputs):
                stub = "aws() { printf '%s' \"$STUB\"; }\n"
                stub_value = outputs if outputs == '' else json.dumps(outputs)
                result = subprocess.run(['bash', '-c', stub + block], capture_output=True, text=True,
                                        env={'PATH': '/usr/local/bin:/usr/bin:/bin', 'STUB': stub_value})
                self.assertEqual('中断' in result.stderr, stopped, result.stderr)
                self.assertEqual('KEY_ID=lab-key' in result.stdout, not stopped)

    def test_bash_blocks_are_syntactically_valid(self):
        blocks = re.findall(r'^ *```bash\n(.*?)^ *```', (LAB / 'README.md').read_text(), re.S | re.M)
        self.assertGreaterEqual(len(blocks), 10)
        for number, block in enumerate(blocks, 1):
            with self.subTest(block=number):
                result = subprocess.run(['bash', '-n'], input=block, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_cleanup_coverage_and_diagram(self):
        candidates, warnings, _, count = check(LAB)
        self.assertEqual(count, 1)
        self.assertEqual(candidates, [])
        self.assertEqual(warnings, [])
        diagram = ET.parse(LAB / 'architecture.drawio')
        self.assertGreater(len(diagram.findall('.//mxCell')), 10)
        readme = (LAB / 'README.md').read_text()
        self.assertIn('](architecture.svg)', readme)
        self.assertNotIn('](architecture.png)', readme)
        for path in LAB.iterdir():
            if path.suffix in {'.md', '.yaml', '.py', '.drawio', '.svg'}:
                self.assertNotRegex(path.read_text(), r'(?<!\d)\d{12}(?!\d)')

    def test_svg_draws_everything_inside_the_view_box(self):
        root = ET.parse(LAB / 'architecture.svg').getroot()
        view = tuple(float(v) for v in root.get('viewBox').split())
        # A size that disagrees with viewBox, or a scale(), would crop or shrink the drawing.
        self.assertEqual(view, (0, 0, float(root.get('width').removesuffix('px')),
                                float(root.get('height').removesuffix('px'))))
        for element in root.iter():
            self.assertIn(element.get('transform', 'translate(0.5,0.5)'), {'translate(0.5,0.5)'})
            self.assertNotIn(element.tag, {SVG + 'foreignObject', SVG + 'image'})
        boxes = [rect_box(rect) for rect in root.iter(SVG + 'rect') if rect.get('width') != '100%']
        boxes += [(x, y, x, y) for path in root.iter(SVG + 'path') for x, y in path_points(path)]
        boxes += [text_box(text, group) for group in root.iter(SVG + 'g')
                  for text in group.findall(SVG + 'text')]
        self.assertGreater(len(boxes), 30)
        for box in boxes:
            self.assertTrue(inside(box, view), box)

    def test_svg_matches_drawio_and_keeps_arrows_visible(self):
        root = ET.parse(LAB / 'architecture.svg').getroot()
        cells = {g.get('data-cell-id'): g for g in root.iter(SVG + 'g') if g.get('data-cell-id')}
        for cell in ET.parse(LAB / 'architecture.drawio').iter('mxCell'):
            if cell.get('value'):
                with self.subTest(cell=cell.get('id')):
                    drawn = [text.text for text in cells[cell.get('id')].iter(SVG + 'text')]
                    self.assertEqual(drawn, cell.get('value').split('\n'))
        shapes = {name: next(cells[name].iter(SVG + 'rect')) for name in DIAGRAM_NODES}
        for name, shape in shapes.items():
            with self.subTest(shape=name):
                self.assertNotIn(shape.get('stroke'), {None, 'none', 'transparent'})
                for group in cells[name].iter(SVG + 'g'):
                    for text in group.findall(SVG + 'text'):
                        self.assertTrue(inside(text_box(text, group), rect_box(shape)), text.text)
        for name in ('trail', 'bucket', 'kms'):
            self.assertTrue(inside(rect_box(shapes[name]), rect_box(shapes['boundary'])))
        for name in DIAGRAM_EDGES:
            with self.subTest(edge=name):
                line, head = cells[name].iter(SVG + 'path')
                self.assertEqual(line.get('stroke-dasharray') is not None, name == 'key')
                self.assertNotIn(head.get('fill'), {None, 'none'})
                points = path_points(line) + path_points(head)
                arrow = (min(x for x, _ in points), min(y for _, y in points),
                         max(x for x, _ in points), max(y for _, y in points))
                self.assertGreater(max(arrow[2] - arrow[0], arrow[3] - arrow[1]), 80)
                labels = [text_box(text, group) for group in cells[name].iter(SVG + 'g')
                          for text in group.findall(SVG + 'text')]
                labels += [rect_box(rect) for rect in cells[name].iter(SVG + 'rect')]
                for label in labels:
                    self.assertFalse(overlaps(label, arrow), (label, arrow))


if __name__ == '__main__':
    unittest.main()
