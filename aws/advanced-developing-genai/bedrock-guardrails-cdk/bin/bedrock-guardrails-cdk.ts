#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { BedrockGuardrailsStack } from '../lib/bedrock-guardrails-stack';

const app = new cdk.App();

// Standard tier の判定を振り分けるガードレールプロファイル。東京(ap-northeast-1)では apac.guardrail.v1:0 を使う。
// ほかのリージョンにデプロイするときは、npx cdk deploy -c guardrailProfileId=us.guardrail.v1:0 のように指定する。
new BedrockGuardrailsStack(app, 'BedrockGuardrailsStack', {
  guardrailProfileId: app.node.tryGetContext('guardrailProfileId') ?? 'apac.guardrail.v1:0',
});
