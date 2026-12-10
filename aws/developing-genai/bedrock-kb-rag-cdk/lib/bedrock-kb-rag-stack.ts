import * as cdk from 'aws-cdk-lib/core';
import * as bedrock from 'aws-cdk-lib/aws-bedrock';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as s3vectors from 'aws-cdk-lib/aws-s3vectors';
import { Construct } from 'constructs';

// 埋め込みモデル: Amazon Titan Text Embeddings V2(1024次元・float32)
export const EMBEDDING_MODEL_ID = 'amazon.titan-embed-text-v2:0';
export const EMBEDDING_DIMENSIONS = 1024;

// ベクトルバケットとインデックスの名前。ベクトルバケットの名前は、アカウントとリージョンの中で一意であればよい
export const VECTOR_BUCKET_NAME = 'bedrock-kb-rag-cdk-vectors';
export const VECTOR_INDEX_NAME = 'bedrock-kb-rag-index';

// Knowledge Bases が S3 Vectors に書き込む本文とメタデータのキー。
// フィルタに使わないキーとしてインデックスに登録し、フィルタできるメタデータのサイズ上限に当たらないようにする
export const NON_FILTERABLE_METADATA_KEYS = ['AMAZON_BEDROCK_TEXT', 'AMAZON_BEDROCK_METADATA'];

// 固定サイズのチャンキング
export const CHUNK_MAX_TOKENS = 300;
export const CHUNK_OVERLAP_PERCENTAGE = 20;

export class BedrockKbRagStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // データソース: 文書と .metadata.json を置く S3 バケット
    const docsBucket = new s3.Bucket(this, 'DocsBucket', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    // ベクトルストア: S3 Vectors のベクトルバケットとインデックス
    const vectorBucket = new s3vectors.CfnVectorBucket(this, 'VectorBucket', {
      vectorBucketName: VECTOR_BUCKET_NAME,
    });
    vectorBucket.applyRemovalPolicy(cdk.RemovalPolicy.DESTROY);

    const vectorIndex = new s3vectors.CfnIndex(this, 'VectorIndex', {
      vectorBucketArn: vectorBucket.attrVectorBucketArn,
      indexName: VECTOR_INDEX_NAME,
      dataType: 'float32',
      dimension: EMBEDDING_DIMENSIONS,
      distanceMetric: 'cosine',
      metadataConfiguration: {
        nonFilterableMetadataKeys: NON_FILTERABLE_METADATA_KEYS,
      },
    });
    vectorIndex.applyRemovalPolicy(cdk.RemovalPolicy.DESTROY);

    // Knowledge Base のサービスロール。このアカウントの Knowledge Base からだけ引き受けられる
    const knowledgeBaseRole = new iam.Role(this, 'KnowledgeBaseRole', {
      assumedBy: new iam.ServicePrincipal('bedrock.amazonaws.com', {
        conditions: {
          StringEquals: { 'aws:SourceAccount': this.account },
          ArnLike: {
            'aws:SourceArn': this.formatArn({
              service: 'bedrock',
              resource: 'knowledge-base',
              resourceName: '*',
            }),
          },
        },
      }),
      description: 'Service role for the Bedrock knowledge base (S3 Vectors)',
    });

    const embeddingModelArn = this.formatArn({
      service: 'bedrock',
      account: '',
      resource: 'foundation-model',
      resourceName: EMBEDDING_MODEL_ID,
    });

    // 最小権限: 埋め込みモデルの呼び出し、データソースの読み取り、ベクトルインデックスの読み書きだけ
    const knowledgeBasePolicy = new iam.Policy(this, 'KnowledgeBaseRolePolicy', {
      roles: [knowledgeBaseRole],
      statements: [
        new iam.PolicyStatement({
          sid: 'InvokeEmbeddingModel',
          actions: ['bedrock:InvokeModel'],
          resources: [embeddingModelArn],
        }),
        new iam.PolicyStatement({
          sid: 'ListDocsBucket',
          actions: ['s3:ListBucket'],
          resources: [docsBucket.bucketArn],
          conditions: { StringEquals: { 'aws:ResourceAccount': this.account } },
        }),
        new iam.PolicyStatement({
          sid: 'ReadDocsObjects',
          actions: ['s3:GetObject'],
          resources: [docsBucket.arnForObjects('*')],
          conditions: { StringEquals: { 'aws:ResourceAccount': this.account } },
        }),
        new iam.PolicyStatement({
          sid: 'ReadWriteVectorIndex',
          actions: [
            's3vectors:PutVectors',
            's3vectors:GetVectors',
            's3vectors:DeleteVectors',
            's3vectors:QueryVectors',
            's3vectors:GetIndex',
          ],
          resources: [vectorIndex.attrIndexArn],
        }),
      ],
    });

    const knowledgeBase = new bedrock.CfnKnowledgeBase(this, 'KnowledgeBase', {
      name: 'bedrock-kb-rag-cdk',
      description: 'RAG hands-on knowledge base backed by Amazon S3 Vectors',
      roleArn: knowledgeBaseRole.roleArn,
      knowledgeBaseConfiguration: {
        type: 'VECTOR',
        vectorKnowledgeBaseConfiguration: {
          embeddingModelArn,
          embeddingModelConfiguration: {
            bedrockEmbeddingModelConfiguration: {
              dimensions: EMBEDDING_DIMENSIONS,
              embeddingDataType: 'FLOAT32',
            },
          },
        },
      },
      storageConfiguration: {
        type: 'S3_VECTORS',
        s3VectorsConfiguration: {
          vectorBucketArn: vectorBucket.attrVectorBucketArn,
          indexArn: vectorIndex.attrIndexArn,
        },
      },
    });
    // ロールのポリシーができてから Knowledge Base を作る(削除のときは Knowledge Base が先に消える)
    knowledgeBase.node.addDependency(knowledgeBasePolicy);

    const dataSource = new bedrock.CfnDataSource(this, 'DocsDataSource', {
      knowledgeBaseId: knowledgeBase.attrKnowledgeBaseId,
      name: 'sample-docs',
      description: 'Markdown documents with .metadata.json files',
      // データソースを消したとき、そのデータソースから作ったベクトルもインデックスから消す
      dataDeletionPolicy: 'DELETE',
      dataSourceConfiguration: {
        type: 'S3',
        s3Configuration: {
          bucketArn: docsBucket.bucketArn,
        },
      },
      vectorIngestionConfiguration: {
        chunkingConfiguration: {
          chunkingStrategy: 'FIXED_SIZE',
          fixedSizeChunkingConfiguration: {
            maxTokens: CHUNK_MAX_TOKENS,
            overlapPercentage: CHUNK_OVERLAP_PERCENTAGE,
          },
        },
      },
    });

    new cdk.CfnOutput(this, 'KnowledgeBaseId', { value: knowledgeBase.attrKnowledgeBaseId });
    new cdk.CfnOutput(this, 'DataSourceId', { value: dataSource.attrDataSourceId });
    new cdk.CfnOutput(this, 'DocsBucketName', { value: docsBucket.bucketName });
  }
}
