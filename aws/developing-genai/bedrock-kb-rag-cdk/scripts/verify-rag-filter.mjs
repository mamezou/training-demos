#!/usr/bin/env node
// sample-docs/ を S3 にアップロードしてデータソースを同期し、
// メタデータのフィルタなし・ありで Retrieve を、フィルタありで RetrieveAndGenerate を呼んで結果と引用を表示する。
//
// スタックの出力値(KnowledgeBaseId、DataSourceId、DocsBucketName)は CloudFormation から読む。
// 認証情報とリージョンは、AWS_PROFILE と AWS_REGION の環境変数(またはプロファイルの設定)から SDK が読む。
//
// 環境変数で変えられる値:
//   QUERY                 質問の文(既定: 在宅勤務をするときに守ることは何ですか?)
//   FILTER_KEY            フィルタに使うメタデータのキー(既定: department)
//   FILTER_VALUE          フィルタに使う値(既定: security)
//   GENERATION_MODEL_ID   回答を生成するモデルの ID か推論プロファイルの ID(既定: jp.anthropic.claude-haiku-4-5-20251001-v1:0)
//   SKIP_INGEST=1         アップロードと同期を飛ばして検索だけを行う
//   STACK_NAME            スタック名(既定: BedrockKbRagStack)

import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { CloudFormationClient, DescribeStacksCommand } from '@aws-sdk/client-cloudformation';
import { PutObjectCommand, S3Client } from '@aws-sdk/client-s3';
import {
  BedrockAgentClient,
  GetIngestionJobCommand,
  StartIngestionJobCommand,
} from '@aws-sdk/client-bedrock-agent';
import {
  BedrockAgentRuntimeClient,
  RetrieveAndGenerateCommand,
  RetrieveCommand,
} from '@aws-sdk/client-bedrock-agent-runtime';

const STACK_NAME = process.env.STACK_NAME ?? 'BedrockKbRagStack';
const QUERY = process.env.QUERY ?? '在宅勤務をするときに守ることは何ですか?';
const FILTER_KEY = process.env.FILTER_KEY ?? 'department';
const FILTER_VALUE = process.env.FILTER_VALUE ?? 'security';
const GENERATION_MODEL_ID = process.env.GENERATION_MODEL_ID ?? 'jp.anthropic.claude-haiku-4-5-20251001-v1:0';
const SKIP_INGEST = process.env.SKIP_INGEST === '1';

const NUMBER_OF_RESULTS = 5;
const POLL_INTERVAL_MS = 10_000;
const INGESTION_TIMEOUT_MS = 15 * 60_000;

const SAMPLE_DOCS_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'sample-docs');

// 推論プロファイルの ID の先頭に付く地域の接頭辞
const INFERENCE_PROFILE_PREFIX = /^(global|us|us-gov|eu|apac|jp|au|in|ca)\./;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function heading(text) {
  console.log(`\n=== ${text} ===`);
}

async function readStack() {
  const cfn = new CloudFormationClient({});
  const { Stacks } = await cfn.send(new DescribeStacksCommand({ StackName: STACK_NAME }));
  const stack = Stacks?.[0];
  if (!stack?.StackId) {
    throw new Error(`スタック ${STACK_NAME} が見つからない`);
  }
  const outputs = Object.fromEntries((stack.Outputs ?? []).map((o) => [o.OutputKey, o.OutputValue]));
  for (const key of ['KnowledgeBaseId', 'DataSourceId', 'DocsBucketName']) {
    if (!outputs[key]) {
      throw new Error(`スタックの出力に ${key} がない`);
    }
  }
  // StackId は arn:<partition>:cloudformation:<region>:<account>:stack/<name>/<id>
  const [, partition, , region, accountId] = stack.StackId.split(':');
  return { outputs, partition, region, accountId };
}

function toModelArn(modelId, { partition, region, accountId }) {
  if (modelId.startsWith('arn:')) {
    return modelId;
  }
  if (INFERENCE_PROFILE_PREFIX.test(modelId)) {
    return `arn:${partition}:bedrock:${region}:${accountId}:inference-profile/${modelId}`;
  }
  return `arn:${partition}:bedrock:${region}::foundation-model/${modelId}`;
}

function contentTypeOf(fileName) {
  if (fileName.endsWith('.json')) return 'application/json';
  if (fileName.endsWith('.md')) return 'text/markdown; charset=utf-8';
  return 'application/octet-stream';
}

async function uploadSampleDocs(region, bucket) {
  const s3 = new S3Client({ region });
  const files = (await readdir(SAMPLE_DOCS_DIR)).filter((f) => !f.startsWith('.')).sort();
  for (const file of files) {
    await s3.send(
      new PutObjectCommand({
        Bucket: bucket,
        Key: file,
        Body: await readFile(path.join(SAMPLE_DOCS_DIR, file)),
        ContentType: contentTypeOf(file),
      }),
    );
    console.log(`  s3://${bucket}/${file}`);
  }
}

async function runIngestion(region, knowledgeBaseId, dataSourceId) {
  const agent = new BedrockAgentClient({ region });
  const started = await agent.send(new StartIngestionJobCommand({ knowledgeBaseId, dataSourceId }));
  const ingestionJobId = started.ingestionJob?.ingestionJobId;
  console.log(`  ingestionJobId: ${ingestionJobId}`);

  const deadline = Date.now() + INGESTION_TIMEOUT_MS;
  for (;;) {
    const { ingestionJob } = await agent.send(
      new GetIngestionJobCommand({ knowledgeBaseId, dataSourceId, ingestionJobId }),
    );
    const status = ingestionJob?.status;
    console.log(`  status: ${status}`);
    if (status === 'COMPLETE') {
      console.log('  statistics:', JSON.stringify(ingestionJob.statistics));
      return;
    }
    if (status === 'FAILED' || status === 'STOPPED') {
      throw new Error(`同期が ${status} で終わった: ${(ingestionJob.failureReasons ?? []).join(' / ')}`);
    }
    if (Date.now() > deadline) {
      throw new Error('同期が15分たっても終わらない');
    }
    await sleep(POLL_INTERVAL_MS);
  }
}

function describeMetadata(metadata = {}) {
  return ['department', 'confidentiality'].map((key) => `${key}=${metadata[key] ?? '-'}`).join(' ');
}

function snippet(text = '') {
  const oneLine = text.replace(/\s+/g, ' ').trim();
  return oneLine.length > 80 ? `${oneLine.slice(0, 80)}…` : oneLine;
}

function retrievalConfiguration(filter) {
  return {
    vectorSearchConfiguration: {
      numberOfResults: NUMBER_OF_RESULTS,
      ...(filter ? { filter } : {}),
    },
  };
}

async function retrieve(runtime, knowledgeBaseId, filter) {
  const { retrievalResults = [] } = await runtime.send(
    new RetrieveCommand({
      knowledgeBaseId,
      retrievalQuery: { text: QUERY },
      retrievalConfiguration: retrievalConfiguration(filter),
    }),
  );
  if (retrievalResults.length === 0) {
    console.log('  (該当なし)');
  }
  retrievalResults.forEach((r, i) => {
    console.log(`  [${i + 1}] score=${r.score?.toFixed(4)} ${r.location?.s3Location?.uri ?? '-'}`);
    console.log(`      ${describeMetadata(r.metadata)}`);
    console.log(`      ${snippet(r.content?.text)}`);
  });
}

async function retrieveAndGenerate(runtime, knowledgeBaseId, modelArn, filter) {
  const response = await runtime.send(
    new RetrieveAndGenerateCommand({
      input: { text: QUERY },
      retrieveAndGenerateConfiguration: {
        type: 'KNOWLEDGE_BASE',
        knowledgeBaseConfiguration: {
          knowledgeBaseId,
          modelArn,
          retrievalConfiguration: retrievalConfiguration(filter),
        },
      },
    }),
  );
  console.log(`\n${response.output?.text ?? ''}\n`);

  heading('引用(citations)');
  const citations = response.citations ?? [];
  if (citations.length === 0) {
    console.log('  (引用なし)');
  }
  citations.forEach((c, i) => {
    console.log(`  [${i + 1}] 回答の部分: ${snippet(c.generatedResponsePart?.textResponsePart?.text)}`);
    for (const ref of c.retrievedReferences ?? []) {
      console.log(`      根拠: ${ref.location?.s3Location?.uri ?? '-'} (${describeMetadata(ref.metadata)})`);
      console.log(`            ${snippet(ref.content?.text)}`);
    }
  });
}

async function main() {
  const { outputs, partition, region, accountId } = await readStack();
  const { KnowledgeBaseId: knowledgeBaseId, DataSourceId: dataSourceId, DocsBucketName: bucket } = outputs;
  console.log(`スタック: ${STACK_NAME} (${region})`);
  console.log(`KnowledgeBaseId: ${knowledgeBaseId} / DataSourceId: ${dataSourceId} / DocsBucketName: ${bucket}`);

  if (SKIP_INGEST) {
    console.log('\nSKIP_INGEST=1 のため、アップロードと同期を飛ばす');
  } else {
    heading('1. sample-docs/ をアップロードする');
    await uploadSampleDocs(region, bucket);
    heading('2. データソースを同期する(StartIngestionJob)');
    await runIngestion(region, knowledgeBaseId, dataSourceId);
  }

  const runtime = new BedrockAgentRuntimeClient({ region });
  const filter = { equals: { key: FILTER_KEY, value: FILTER_VALUE } };
  console.log(`\n質問: ${QUERY}`);

  heading('3. Retrieve(フィルタなし)');
  await retrieve(runtime, knowledgeBaseId);

  heading(`4. Retrieve(フィルタ: ${FILTER_KEY} = ${FILTER_VALUE})`);
  await retrieve(runtime, knowledgeBaseId, filter);

  const modelArn = toModelArn(GENERATION_MODEL_ID, { partition, region, accountId });
  heading(`5. RetrieveAndGenerate(フィルタ: ${FILTER_KEY} = ${FILTER_VALUE})`);
  console.log(`  モデル: ${modelArn}`);
  await retrieveAndGenerate(runtime, knowledgeBaseId, modelArn, filter);
}

main().catch((err) => {
  console.error(`\nエラー: ${err.name ?? 'Error'}: ${err.message}`);
  process.exitCode = 1;
});
