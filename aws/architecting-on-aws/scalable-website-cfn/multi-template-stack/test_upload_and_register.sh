#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
WORK_DIR=$(mktemp -d "${PWD}/.upload-and-register-test.XXXXXX")
trap 'rm -rf -- "$WORK_DIR"' EXIT
mkdir -p "$WORK_DIR/bin" "$WORK_DIR/templates"
touch "$WORK_DIR/templates/a.yml" "$WORK_DIR/templates/b.yaml" \
  "$WORK_DIR/templates/c.yml" "$WORK_DIR/templates/notes.txt"

# This executable replaces AWS CLI completely; no credentials or network are used.
cat > "$WORK_DIR/bin/aws" <<'FAKE_AWS'
#!/bin/bash
set -euo pipefail
printf '<%s>' "$@" >> "$AWS_CALL_LOG"
printf '\n' >> "$AWS_CALL_LOG"
case "$1 $2" in
  's3api head-bucket')
    case "$TEST_SCENARIO" in
      bucket_failure|bucket_success) exit 1 ;;
    esac
    ;;
  's3 mb')
    if [[ "$TEST_SCENARIO" == bucket_failure ]]; then exit 42; fi
    ;;
  's3 cp')
    if [[ "$TEST_SCENARIO" == upload_failure && "$3" == ./templates/b.yaml ]]; then
      exit 43
    fi
    ;;
  'ssm put-parameter')
    if [[ "$TEST_SCENARIO" == ssm_failure && "$4" == b-url ]]; then
      exit 44
    fi
    ;;
  *) echo "Unexpected AWS command" >&2; exit 99 ;;
esac
exit 0
FAKE_AWS
chmod +x "$WORK_DIR/bin/aws"

fail() {
  echo "FAIL: $*" >&2
  cat "$WORK_DIR/output" >&2
  exit 1
}

expected_call() {
  printf '<%s>' "$@" >> "$WORK_DIR/expected"
  printf '\n' >> "$WORK_DIR/expected"
}

run_case() {
  local scenario=$1 profile=$2 expected_status=$3 status=0 file error
  local profile_args=()
  if [[ -n "$profile" ]]; then profile_args=(--profile "$profile"); fi
  : > "$WORK_DIR/calls"
  : > "$WORK_DIR/expected"
  (
    cd "$WORK_DIR"
    export PATH="$WORK_DIR/bin:$PATH"
    export AWS_CALL_LOG="$WORK_DIR/calls" TEST_SCENARIO="$scenario"
    if [[ -n "$profile" ]]; then export AWS_PROFILE="$profile"; else unset AWS_PROFILE; fi
    bash "$SCRIPT_DIR/upload_and_register.sh"
  ) > "$WORK_DIR/output" 2>&1 || status=$?

  if [[ "$expected_status" == success ]]; then
    [[ "$status" -eq 0 ]] || fail "$scenario: expected exit 0, got $status"
    [[ $(cat "$WORK_DIR/output") == *"All templates have been uploaded and registered in Parameter Store."* ]] \
      || fail "$scenario: missing success message"
  else
    [[ "$status" -ne 0 ]] || fail "$scenario: expected nonzero exit"
    if [[ $(cat "$WORK_DIR/output") == *"All templates have been uploaded and registered in Parameter Store."* ]]; then
      fail "$scenario: unexpected success message"
    fi
    case "$scenario" in
      bucket_failure) error="Error: Failed to create S3 bucket" ;;
      upload_failure) error="Error: Failed to upload b.yaml to S3." ;;
      ssm_failure) error="Error: Failed to register b-url in Parameter Store." ;;
    esac
    [[ $(cat "$WORK_DIR/output") == *"$error"* ]] || fail "$scenario: missing error message"
    if [[ $(cat "$WORK_DIR/output") == *"Uploaded and registered: b.yaml"* ||
          $(cat "$WORK_DIR/output") == *"Uploading c.yml"* ]]; then
      fail "$scenario: continued processing after failure"
    fi
  fi

  # Compare every invocation, including argument boundaries, profile and region.
  expected_call s3api head-bucket --bucket cfn-wordpress-multitemplate "${profile_args[@]}"
  if [[ "$scenario" == bucket_failure || "$scenario" == bucket_success ]]; then
    expected_call s3 mb s3://cfn-wordpress-multitemplate --region ap-northeast-1 "${profile_args[@]}"
  fi
  if [[ "$scenario" != bucket_failure ]]; then
    for file in a.yml b.yaml c.yml; do
      expected_call s3 cp "./templates/$file" "s3://cfn-wordpress-multitemplate/wordpress/$file" \
        --region ap-northeast-1 "${profile_args[@]}"
      if [[ "$scenario" == upload_failure && "$file" == b.yaml ]]; then break; fi
      expected_call ssm put-parameter --name "${file%.*}-url" --type String \
        --value "https://cfn-wordpress-multitemplate.s3.ap-northeast-1.amazonaws.com/wordpress/$file" \
        --overwrite --region ap-northeast-1 "${profile_args[@]}"
      if [[ "$scenario" == ssm_failure && "$file" == b.yaml ]]; then break; fi
    done
  fi
  diff -u "$WORK_DIR/expected" "$WORK_DIR/calls" || fail "$scenario: unexpected AWS invocations"
  echo "PASS: $scenario (profile: ${profile:-default})"
}

run_case success '' success
run_case success 'test profile' success
run_case bucket_success 'test profile' success
run_case bucket_failure 'test profile' failure
run_case upload_failure 'test profile' failure
run_case ssm_failure 'test profile' failure
echo 'All tests passed.'
