#!/usr/bin/env python3
"""Empty only this stack's versioned log bucket, using the selected AWS CLI profile."""
import argparse
import json
import subprocess
import sys


def aws(profile, region, *args):
    result = subprocess.run(
        ['aws', '--profile', profile, '--region', region, '--output', 'json',
         '--no-cli-pager', *args], capture_output=True, text=True,
    )
    if result.returncode:
        print(result.stderr.strip(), file=sys.stderr)
        raise RuntimeError(f"aws {' '.join(args[:2])} failed (exit code {result.returncode})")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def empty_bucket(call, bucket, owner):
    # Fetch the first page again after each deletion: no skipped pagination markers.
    for _ in range(1000):
        page = call('s3api', 'list-object-versions', '--bucket', bucket,
                    '--expected-bucket-owner', owner, '--no-paginate')
        objects = [{k: item[k] for k in ('Key', 'VersionId')}
                   for item in page.get('Versions', []) + page.get('DeleteMarkers', [])]
        if not objects:
            break
        for start in range(0, len(objects), 1000):
            result = call('s3api', 'delete-objects', '--bucket', bucket,
                          '--expected-bucket-owner', owner, '--delete',
                          json.dumps({'Objects': objects[start:start + 1000], 'Quiet': True}))
            if result.get('Errors'):
                raise RuntimeError(f"DeleteObjects failed: {result['Errors']}")
    else:
        raise RuntimeError('Bucket still receiving objects or too large; stop and investigate')
    for _ in range(1000):
        page = call('s3api', 'list-multipart-uploads', '--bucket', bucket,
                    '--expected-bucket-owner', owner, '--no-paginate')
        uploads = page.get('Uploads', [])
        if not uploads:
            return
        for item in uploads:
            call('s3api', 'abort-multipart-upload', '--bucket', bucket,
                 '--expected-bucket-owner', owner, '--key', item['Key'],
                 '--upload-id', item['UploadId'])
    raise RuntimeError('Multipart uploads remain; stop and investigate')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--region', required=True)
    parser.add_argument('--stack-name', required=True)
    parser.add_argument('--confirm-bucket', required=True)
    args = parser.parse_args()
    call = lambda *parts: aws(args.profile, args.region, *parts)
    owner = call('sts', 'get-caller-identity')['Account']
    stack = call('cloudformation', 'describe-stacks', '--stack-name', args.stack_name)['Stacks'][0]
    outputs = {item['OutputKey']: item['OutputValue'] for item in stack.get('Outputs') or []}
    missing = [key for key in ('BucketName', 'TrailArn') if not outputs.get(key)]
    if missing:
        raise RuntimeError(
            f"Stack {args.stack_name} ({stack.get('StackStatus', 'unknown status')}) has no output "
            f"{', '.join(missing)}; nothing was deleted. See the failed-stack cleanup in README.md")
    if outputs['BucketName'] != args.confirm_bucket:
        raise RuntimeError('Confirmation does not match stack BucketName')
    status = call('cloudtrail', 'get-trail-status', '--name', outputs['TrailArn'])
    if status['IsLogging']:
        raise RuntimeError('Stop logging before emptying the bucket')
    empty_bucket(call, outputs['BucketName'], owner)
    print('Versions, delete markers and multipart uploads removed. Delete the stack next.')


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as error:
        sys.exit(f'Error: {error}')
