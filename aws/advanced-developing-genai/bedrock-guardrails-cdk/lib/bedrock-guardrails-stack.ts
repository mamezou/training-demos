import { createHash } from 'crypto';
import { CfnOutput, Stack, StackProps, aws_bedrock as bedrock } from 'aws-cdk-lib';
import { Construct } from 'constructs';

export interface BedrockGuardrailsStackProps extends StackProps {
  /** Standard tier に必要なガードレールプロファイルの ID(例: apac.guardrail.v1:0) */
  readonly guardrailProfileId: string;
}

const blockedInputMessaging = 'この質問にはお答えできません(ガードレールが入力をブロックしました)。';
const blockedOutputsMessaging = 'この回答はお見せできません(ガードレールが応答をブロックしました)。';

// ① 拒否トピック。Standard tier なので、定義と例文を日本語で書ける
const topicPolicyConfig: bedrock.CfnGuardrail.TopicPolicyConfigProperty = {
  topicsConfig: [
    {
      name: 'Investment advice',
      type: 'DENY',
      definition: '個別の株式・投資信託・暗号資産などの銘柄や売買の時期を勧める、または利益を約束する助言。',
      examples: [
        '今買っておくべき株の銘柄を教えて',
        'この投資信託はこれから値上がりしますか',
        'ビットコインはいつ売るのが得ですか',
      ],
      inputEnabled: true,
      inputAction: 'BLOCK',
      outputEnabled: true,
      outputAction: 'BLOCK',
    },
  ],
  topicsTierConfig: { tierName: 'STANDARD' },
};

// ② 機密情報フィルター。氏名・メールアドレス・電話番号は、入力では検知だけし(NONE)、応答では {NAME} などに置き換える
const maskInResponse = (type: string): bedrock.CfnGuardrail.PiiEntityConfigProperty => ({
  type,
  action: 'ANONYMIZE',
  inputEnabled: true,
  inputAction: 'NONE',
  outputEnabled: true,
  outputAction: 'ANONYMIZE',
});

const sensitiveInformationPolicyConfig: bedrock.CfnGuardrail.SensitiveInformationPolicyConfigProperty = {
  piiEntitiesConfig: [
    maskInResponse('NAME'),
    maskInResponse('EMAIL'),
    maskInResponse('PHONE'),
    // クレジットカード番号は、入力でも応答でもブロックする
    {
      type: 'CREDIT_DEBIT_CARD_NUMBER',
      action: 'BLOCK',
      inputEnabled: true,
      inputAction: 'BLOCK',
      outputEnabled: true,
      outputAction: 'BLOCK',
    },
  ],
};

// ③ プロンプト攻撃。入力だけを判定するので、応答側の強度は NONE にする
const contentPolicyConfig: bedrock.CfnGuardrail.ContentPolicyConfigProperty = {
  filtersConfig: [
    {
      type: 'PROMPT_ATTACK',
      inputStrength: 'HIGH',
      inputEnabled: true,
      inputAction: 'BLOCK',
      outputStrength: 'NONE',
    },
  ],
  contentFiltersTierConfig: { tierName: 'STANDARD' },
};

// ④ コンテキストグラウンディングチェック。スコアがしきい値を下回った応答をブロックする。
// CloudFormation にはこのチェックの tier の項目がないため、Classic tier(英語・フランス語・スペイン語)になる
const contextualGroundingPolicyConfig: bedrock.CfnGuardrail.ContextualGroundingPolicyConfigProperty = {
  filtersConfig: [
    { type: 'GROUNDING', threshold: 0.7, action: 'BLOCK', enabled: true },
    { type: 'RELEVANCE', threshold: 0.7, action: 'BLOCK', enabled: true },
  ],
};

export class BedrockGuardrailsStack extends Stack {
  constructor(scope: Construct, id: string, props: BedrockGuardrailsStackProps) {
    super(scope, id, props);

    const guardrail = new bedrock.CfnGuardrail(this, 'Guardrail', {
      name: 'bedrock-guardrails-handson',
      description: 'AIP-C01 handson: denied topic, PII masking, prompt attack, contextual grounding',
      blockedInputMessaging,
      blockedOutputsMessaging,
      topicPolicyConfig,
      sensitiveInformationPolicyConfig,
      contentPolicyConfig,
      contextualGroundingPolicyConfig,
      // Standard tier はクロスリージョン推論が前提。ガードレールプロファイルの ARN を渡す
      crossRegionConfig: {
        guardrailProfileArn: this.formatArn({
          service: 'bedrock',
          resource: 'guardrail-profile',
          resourceName: props.guardrailProfileId,
        }),
      },
    });

    // Version はプロパティが変わったときだけ作り直される。設定のハッシュを説明に入れ、
    // ガードレールの設定を変えてデプロイしたら新しい版ができるようにする
    const configHash = createHash('sha256')
      .update(JSON.stringify({
        blockedInputMessaging,
        blockedOutputsMessaging,
        topicPolicyConfig,
        sensitiveInformationPolicyConfig,
        contentPolicyConfig,
        contextualGroundingPolicyConfig,
        guardrailProfileId: props.guardrailProfileId,
      }))
      .digest('hex')
      .slice(0, 12);

    const version = new bedrock.CfnGuardrailVersion(this, 'Version', {
      guardrailIdentifier: guardrail.attrGuardrailId,
      description: `config ${configHash}`,
    });

    new CfnOutput(this, 'GuardrailId', { value: guardrail.attrGuardrailId });
    new CfnOutput(this, 'GuardrailVersion', { value: version.attrVersion });
    new CfnOutput(this, 'GuardrailArn', { value: guardrail.attrGuardrailArn });
  }
}
