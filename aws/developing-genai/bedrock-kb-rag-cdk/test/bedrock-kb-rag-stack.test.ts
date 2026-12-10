import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { BedrockKbRagStack } from '../lib/bedrock-kb-rag-stack';

const app = new cdk.App();
const stack = new BedrockKbRagStack(app, 'BedrockKbRagStack', {});
const template = Template.fromStack(stack);

const logicalIdOf = (type: string): string => {
  const ids = Object.keys(template.findResources(type));
  expect(ids).toHaveLength(1);
  return ids[0];
};

const knowledgeBasePolicyId = (): string => {
  const ids = Object.keys(
    template.findResources('AWS::IAM::Policy', {
      Properties: { Roles: [{ Ref: Match.stringLikeRegexp('^KnowledgeBaseRole') }] },
    }),
  );
  expect(ids).toHaveLength(1);
  return ids[0];
};

test('データソースのバケットは公開を止め、スタックの削除で中身ごと消える', () => {
  template.hasResource('AWS::S3::Bucket', {
    DeletionPolicy: 'Delete',
    UpdateReplacePolicy: 'Delete',
    Properties: Match.objectLike({
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      Tags: Match.arrayWith([{ Key: 'aws-cdk:auto-delete-objects', Value: 'true' }]),
    }),
  });
  template.resourceCountIs('Custom::S3AutoDeleteObjects', 1);
});

test('S3 Vectors のインデックスは Titan Text Embeddings V2 に合わせ、Bedrock の本文とメタデータをフィルタ対象から外す', () => {
  template.hasResource('AWS::S3Vectors::VectorBucket', {
    DeletionPolicy: 'Delete',
    Properties: { VectorBucketName: 'bedrock-kb-rag-cdk-vectors' },
  });
  template.hasResource('AWS::S3Vectors::Index', {
    DeletionPolicy: 'Delete',
    Properties: {
      VectorBucketArn: { 'Fn::GetAtt': [logicalIdOf('AWS::S3Vectors::VectorBucket'), 'VectorBucketArn'] },
      IndexName: 'bedrock-kb-rag-index',
      DataType: 'float32',
      Dimension: 1024,
      DistanceMetric: 'cosine',
      MetadataConfiguration: {
        NonFilterableMetadataKeys: ['AMAZON_BEDROCK_TEXT', 'AMAZON_BEDROCK_METADATA'],
      },
    },
  });
});

test('Knowledge Base は S3 Vectors に保存し、ロールのポリシーができてから作られる', () => {
  const vectorBucketId = logicalIdOf('AWS::S3Vectors::VectorBucket');
  const indexId = logicalIdOf('AWS::S3Vectors::Index');
  template.hasResource('AWS::Bedrock::KnowledgeBase', {
    DependsOn: Match.arrayWith([knowledgeBasePolicyId()]),
    Properties: Match.objectLike({
      RoleArn: { 'Fn::GetAtt': [Match.stringLikeRegexp('^KnowledgeBaseRole'), 'Arn'] },
      KnowledgeBaseConfiguration: {
        Type: 'VECTOR',
        VectorKnowledgeBaseConfiguration: {
          EmbeddingModelArn: {
            'Fn::Join': ['', Match.arrayWith(['::foundation-model/amazon.titan-embed-text-v2:0'])],
          },
          EmbeddingModelConfiguration: {
            BedrockEmbeddingModelConfiguration: { Dimensions: 1024, EmbeddingDataType: 'FLOAT32' },
          },
        },
      },
      StorageConfiguration: {
        Type: 'S3_VECTORS',
        S3VectorsConfiguration: {
          VectorBucketArn: { 'Fn::GetAtt': [vectorBucketId, 'VectorBucketArn'] },
          IndexArn: { 'Fn::GetAtt': [indexId, 'IndexArn'] },
        },
      },
    }),
  });
});

test('データソースは S3 バケットを固定サイズでチャンキングし、削除のときにベクトルも消す', () => {
  template.hasResourceProperties('AWS::Bedrock::DataSource', {
    KnowledgeBaseId: { 'Fn::GetAtt': [logicalIdOf('AWS::Bedrock::KnowledgeBase'), 'KnowledgeBaseId'] },
    DataDeletionPolicy: 'DELETE',
    DataSourceConfiguration: {
      Type: 'S3',
      S3Configuration: { BucketArn: { 'Fn::GetAtt': [Match.stringLikeRegexp('^DocsBucket'), 'Arn'] } },
    },
    VectorIngestionConfiguration: {
      ChunkingConfiguration: {
        ChunkingStrategy: 'FIXED_SIZE',
        FixedSizeChunkingConfiguration: { MaxTokens: 300, OverlapPercentage: 20 },
      },
    },
  });
});

test('サービスロールは、このアカウントの Knowledge Base からだけ引き受けられる', () => {
  template.hasResourceProperties('AWS::IAM::Role', {
    AssumeRolePolicyDocument: {
      Statement: [
        {
          Action: 'sts:AssumeRole',
          Effect: 'Allow',
          Principal: { Service: 'bedrock.amazonaws.com' },
          Condition: {
            StringEquals: { 'aws:SourceAccount': { Ref: 'AWS::AccountId' } },
            ArnLike: {
              'aws:SourceArn': { 'Fn::Join': ['', Match.arrayWith([':knowledge-base/*'])] },
            },
          },
        },
      ],
    },
  });
});

test('サービスロールのポリシーは、埋め込みモデル・データソースの読み取り・ベクトルインデックスの操作だけを許可する', () => {
  const policyId = knowledgeBasePolicyId();
  const statements = template.toJSON().Resources[policyId].Properties.PolicyDocument.Statement as Array<{
    Sid: string;
    Action: string | string[];
    Resource: unknown;
  }>;

  expect(statements.map((s) => s.Sid).sort()).toEqual(
    ['InvokeEmbeddingModel', 'ListDocsBucket', 'ReadDocsObjects', 'ReadWriteVectorIndex'].sort(),
  );

  const bySid = Object.fromEntries(statements.map((s) => [s.Sid, s]));
  expect(bySid.InvokeEmbeddingModel.Action).toBe('bedrock:InvokeModel');
  expect(JSON.stringify(bySid.InvokeEmbeddingModel.Resource)).toContain(
    '::foundation-model/amazon.titan-embed-text-v2:0',
  );
  expect(bySid.ListDocsBucket.Action).toBe('s3:ListBucket');
  expect(bySid.ReadDocsObjects.Action).toBe('s3:GetObject');
  expect([...(bySid.ReadWriteVectorIndex.Action as string[])].sort()).toEqual(
    [
      's3vectors:DeleteVectors',
      's3vectors:GetIndex',
      's3vectors:GetVectors',
      's3vectors:PutVectors',
      's3vectors:QueryVectors',
    ].sort(),
  );
  expect(bySid.ReadWriteVectorIndex.Resource).toEqual({
    'Fn::GetAtt': [logicalIdOf('AWS::S3Vectors::Index'), 'IndexArn'],
  });

  // ワイルドカードのアクションと、全リソース("*")への許可がない
  for (const s of statements) {
    const actions = Array.isArray(s.Action) ? s.Action : [s.Action];
    for (const action of actions) {
      expect(action).not.toContain('*');
    }
    expect(s.Resource).not.toEqual('*');
  }
});

test('Knowledge Base の ID、データソースの ID、バケット名を出力する', () => {
  template.hasOutput('KnowledgeBaseId', {
    Value: { 'Fn::GetAtt': [logicalIdOf('AWS::Bedrock::KnowledgeBase'), 'KnowledgeBaseId'] },
  });
  template.hasOutput('DataSourceId', {
    Value: { 'Fn::GetAtt': [logicalIdOf('AWS::Bedrock::DataSource'), 'DataSourceId'] },
  });
  template.hasOutput('DocsBucketName', { Value: { Ref: Match.stringLikeRegexp('^DocsBucket') } });
});
