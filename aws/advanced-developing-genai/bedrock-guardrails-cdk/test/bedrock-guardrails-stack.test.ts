import * as cdk from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { BedrockGuardrailsStack } from '../lib/bedrock-guardrails-stack';

const synth = (guardrailProfileId: string) =>
  Template.fromStack(new BedrockGuardrailsStack(new cdk.App(), 'BedrockGuardrailsStack', { guardrailProfileId }));

const template = synth('apac.guardrail.v1:0');

test('拒否トピック(TopicPolicyConfig)を Standard tier で定義し、入力と応答の両方でブロックする', () => {
  template.hasResourceProperties('AWS::Bedrock::Guardrail', {
    TopicPolicyConfig: {
      TopicsConfig: [
        Match.objectLike({
          Name: 'Investment advice',
          Type: 'DENY',
          InputAction: 'BLOCK',
          OutputAction: 'BLOCK',
        }),
      ],
      TopicsTierConfig: { TierName: 'STANDARD' },
    },
  });
});

test('機密情報フィルター(SensitiveInformationPolicyConfig)は氏名・メールアドレス・電話番号を応答でマスクし、カード番号をブロックする', () => {
  const maskInResponse = (type: string) =>
    Match.objectLike({ Type: type, InputAction: 'NONE', OutputAction: 'ANONYMIZE' });
  template.hasResourceProperties('AWS::Bedrock::Guardrail', {
    SensitiveInformationPolicyConfig: {
      PiiEntitiesConfig: Match.arrayWith([
        maskInResponse('NAME'),
        maskInResponse('EMAIL'),
        maskInResponse('PHONE'),
        Match.objectLike({ Type: 'CREDIT_DEBIT_CARD_NUMBER', InputAction: 'BLOCK', OutputAction: 'BLOCK' }),
      ]),
    },
  });
});

test('コンテンツフィルター(ContentPolicyConfig)に PROMPT_ATTACK があり、入力だけを判定する', () => {
  template.hasResourceProperties('AWS::Bedrock::Guardrail', {
    ContentPolicyConfig: {
      FiltersConfig: Match.arrayWith([
        Match.objectLike({
          Type: 'PROMPT_ATTACK',
          InputStrength: 'HIGH',
          InputAction: 'BLOCK',
          OutputStrength: 'NONE',
        }),
      ]),
      ContentFiltersTierConfig: { TierName: 'STANDARD' },
    },
  });
});

test('コンテキストグラウンディングチェック(ContextualGroundingPolicyConfig)で GROUNDING と RELEVANCE を判定する', () => {
  template.hasResourceProperties('AWS::Bedrock::Guardrail', {
    ContextualGroundingPolicyConfig: {
      FiltersConfig: Match.arrayWith([
        Match.objectLike({ Type: 'GROUNDING', Threshold: 0.7, Action: 'BLOCK' }),
        Match.objectLike({ Type: 'RELEVANCE', Threshold: 0.7, Action: 'BLOCK' }),
      ]),
    },
  });
});

test('Standard tier のためにガードレールプロファイル apac.guardrail.v1:0 を指定する', () => {
  const guardrails = template.findResources('AWS::Bedrock::Guardrail');
  const [guardrail] = Object.values(guardrails);
  expect(JSON.stringify(guardrail.Properties.CrossRegionConfig.GuardrailProfileArn)).toContain(
    ':guardrail-profile/apac.guardrail.v1:0',
  );
});

test('GuardrailVersion(AWS::Bedrock::GuardrailVersion)がガードレールの ID を参照して作られる', () => {
  template.resourceCountIs('AWS::Bedrock::GuardrailVersion', 1);
  template.hasResourceProperties('AWS::Bedrock::GuardrailVersion', {
    GuardrailIdentifier: { 'Fn::GetAtt': [Match.stringLikeRegexp('^Guardrail'), 'GuardrailId'] },
  });
});

test('設定を変えると GuardrailVersion の説明が変わり、新しい版が作られる', () => {
  const description = (t: Template) =>
    Object.values(t.findResources('AWS::Bedrock::GuardrailVersion'))[0].Properties.Description;
  expect(description(synth('us.guardrail.v1:0'))).not.toEqual(description(template));
});

test('出力は GuardrailId・GuardrailVersion・GuardrailArn の3つ', () => {
  expect(Object.keys(template.findOutputs('*')).sort()).toEqual(['GuardrailArn', 'GuardrailId', 'GuardrailVersion']);
});

test('作るリソースは Guardrail と GuardrailVersion だけで、維持費のかかるリソースを作らない', () => {
  const types = Object.values(template.toJSON().Resources as Record<string, { Type: string }>)
    .map((resource) => resource.Type)
    .filter((type) => type !== 'AWS::CDK::Metadata');
  expect(types.sort()).toEqual(['AWS::Bedrock::Guardrail', 'AWS::Bedrock::GuardrailVersion']);
});
