#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { BedrockKbRagStack } from '../lib/bedrock-kb-rag-stack';

const app = new cdk.App();

// リージョンは環境変数 AWS_REGION(手順では ap-northeast-1)で決める
new BedrockKbRagStack(app, 'BedrockKbRagStack', {});
