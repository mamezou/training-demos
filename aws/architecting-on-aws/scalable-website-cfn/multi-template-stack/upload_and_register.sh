#!/bin/bash

# Config
S3_BUCKET_NAME="cfn-wordpress-multitemplate"
S3_BASE_PATH="wordpress"
AWS_REGION="ap-northeast-1"
TEMPLATE_DIR="./templates"
# 使う AWS プロファイルは環境変数 AWS_PROFILE で指定する (未設定なら既定の資格情報)
AWS_PROFILE="${AWS_PROFILE:-}"

# Determine if a profile is specified
if [ -n "$AWS_PROFILE" ]; then
  PROFILE_ARGS=(--profile "$AWS_PROFILE")
else
  PROFILE_ARGS=()
fi

# Function to check if S3 bucket exists, and create it if not
check_and_create_bucket() {
  echo "Checking if S3 bucket '${S3_BUCKET_NAME}' exists..."
  if ! aws s3api head-bucket --bucket "${S3_BUCKET_NAME}" "${PROFILE_ARGS[@]}" > /dev/null 2>&1; then
    echo "S3 bucket '${S3_BUCKET_NAME}' does not exist. Creating..."
    if ! aws s3 mb "s3://${S3_BUCKET_NAME}" --region "${AWS_REGION}" "${PROFILE_ARGS[@]}"; then
      echo "Error: Failed to create S3 bucket '${S3_BUCKET_NAME}'."
      exit 1
    fi

    echo "S3 bucket '${S3_BUCKET_NAME}' created successfully."
  else
    echo "S3 bucket '${S3_BUCKET_NAME}' already exists."
  fi
}

# Function to upload to S3 and register in Parameter Store
upload_and_register() {
  local file_name=$1
  local s3_key="${S3_BASE_PATH}/${file_name}"
  local s3_url="https://${S3_BUCKET_NAME}.s3.${AWS_REGION}.amazonaws.com/${s3_key}"
  local parameter_name="${file_name%.*}-url"

  # Replace backslashes with forward slashes (Windows compatibility)
  parameter_name=${parameter_name//\'/}

  echo "Uploading ${file_name} to S3..."
  if ! aws s3 cp "${TEMPLATE_DIR}/${file_name}" "s3://${S3_BUCKET_NAME}/${s3_key}" --region "${AWS_REGION}" "${PROFILE_ARGS[@]}"; then
    echo "Error: Failed to upload ${file_name} to S3."
    return 1
  fi

  # Debug log for parameter name and S3 URL
  echo "S3 URL: '${s3_url}'"
  echo "Generated Parameter Name: ${parameter_name}"

  echo "Registering ${parameter_name} in Parameter Store..."
  if ! aws ssm put-parameter \
    --name "${parameter_name}" \
    --type String \
    --value "${s3_url}" \
    --overwrite \
    --region "${AWS_REGION}" "${PROFILE_ARGS[@]}"; then
    echo "Error: Failed to register ${parameter_name} in Parameter Store."
    return 1
  fi

  echo "Uploaded and registered: ${file_name} -> ${parameter_name}"
}

# Main process
if [ ! -d "${TEMPLATE_DIR}" ]; then
  echo "Error: Template directory '${TEMPLATE_DIR}' does not exist."
  exit 1
fi

# Check and create the S3 bucket if necessary
check_and_create_bucket

# Process templates in the directory
for path in "${TEMPLATE_DIR}"/*; do
  # ディレクトリが空のときはパターンがそのまま残るので飛ばす
  [ -e "$path" ] || [ -L "$path" ] || continue
  file=${path##*/}
  if [[ $file == *.yml || $file == *.yaml ]]; then
    upload_and_register "$file" || exit 1
  else
    echo "Skipping non-template file: $file"
  fi
done

echo "All templates have been uploaded and registered in Parameter Store."
