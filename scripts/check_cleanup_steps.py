#!/usr/bin/env python3
"""ハンズオンの削除手順の漏れを検出する静的チェック。

CloudFormation テンプレートから、スタックを削除しても残り得るリソースを抽出し、
同じハンズオンの README の削除手順に記載があるかを照合する。
リポジトリ内のファイルだけを読む。AWS には接続しない。

使い方:
    pip install -r scripts/requirements.txt         # PyYAML を入れる
    python3 scripts/check_cleanup_steps.py          # aws/ を検査する
    python3 scripts/check_cleanup_steps.py <dir>    # 検査するディレクトリを指定する
    python3 -m unittest discover -s scripts         # 単体テスト

終了コード:
    0 = 候補も、終了コードに影響する警告もない
    1 = 漏れの候補あり (警告もある場合を含む)
    2 = 実行できない
    3 = 候補はないが、解析できないテンプレートやリソースがあり、漏れがないとは言えない
警告は標準エラーに出す。解析できないファイルのうち、CloudFormation の記述が見当たらないもの
(Helm のテンプレートなど) は、警告は出すが終了コードには影響させない。

「記載あり」とみなす条件:
    README の削除の見出し (「削除」「片付け」などで終わる見出し) の下に、リソースを空にするか
    削除する文またはコマンドがある。リソースは論理 ID かリソース名で見分ける。
    名前が出てくるだけの文や、「スタックを削除すると DataBucket も消えます」のような文は数えない。
    Bucket や Table のような一般的な語の名前は、文中では `Bucket` のように囲んだものだけを数える。
    リソース種別 (AWS::S3::Bucket など) は、同じ README で扱う同種のリソースが 1 つのときだけ数える。
    スナップショットが残る場合は、同じ文か同じコマンドにスナップショットへの言及も要る。
    文の判定は正規表現による近似なので、候補は手順書を読んで確かめる。

対象外: CDK のコード (合成前なのでテンプレートがない)、テンプレートの外で作るリソース。
"""

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

try:
    import yaml
except ImportError as error:
    message = "PyYAML が必要です (pip install -r scripts/requirements.txt)"
    if __name__ == "__main__":
        print(f"エラー: {message}", file=sys.stderr)
        sys.exit(2)
    raise ImportError(message) from error

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "aws"
TEMPLATE_SUFFIXES = {".yaml", ".yml", ".json", ".template"}
SKIP_DIRS = {"node_modules", "cdk.out", ".git", ".venv"}

BUCKET_TYPES = {"AWS::S3::Bucket", "AWS::S3Express::DirectoryBucket"}
ECR_REPOSITORY = "AWS::ECR::Repository"
RDS_INSTANCE = "AWS::RDS::DBInstance"
RDS_CLUSTER = "AWS::RDS::DBCluster"

# 解析できないファイルが CloudFormation テンプレートらしいかの判定に使う
TEMPLATE_HINT = re.compile(
    r"AWSTemplateFormatVersion|\bAWS::[A-Za-z0-9]+::|^[\s{]*[\"']?Resources[\"']?\s*:", re.M
)

# リソース名を指定するプロパティ。README がリソース名で書かれている場合の照合に使う
NAME_PROPERTIES = (
    "BucketName",
    "RepositoryName",
    "DBInstanceIdentifier",
    "DBClusterIdentifier",
    "TableName",
    "LogGroupName",
    "Name",
)

AWS_SERVICES = {"s3", "s3api", "rds", "ecr", "cloudformation"}
AWS_COMMAND = re.compile(r"(?<![A-Za-z0-9_-])aws\s+([^;|&]+)", re.I)

# 「削除保護の設定」や「DeletionPolicy について」を除くため、見出しの末尾で判定する
CLEANUP_HEADING = re.compile(
    r"(?:削除|片[付づ]け|後始末|クリーンアップ)(?:する|します|しましょう|してください|の?(?:手順|方法|作業))?$"
    r"|\b(?:clean(?:ing)?[\s-]*up|tear(?:ing)?[\s-]*down|delet(?:e|ing)|remov(?:e|ing)|destroy(?:ing)?)"
    r"(?:\s+(?:(?:the|your|all|aws)\s+)*(?:resources?|stacks?|steps?|procedure|environment))?$",
    re.I,
)
SNAPSHOT_WORD = re.compile(r"スナップショット|snapshot", re.I)
# Bucket、Db、DB、Table1 のような 1 語だけの名前
SINGLE_WORD = re.compile(r"(?:[A-Z]?[a-z]+|[A-Z]+)\d*")
# BUCKET=$(...) と for g in $(...)
ASSIGNMENT = re.compile(r"\s*(?:export\s+)?(\w+)=(.+)|\s*for\s+(\w+)\s+in\s+(.+)")

# 「削除されます」「空にする必要はありません」のような、手順ではない言い方を除く
NOT_A_STEP = (
    r"(?!され|でき(?:な|ませ)|し(?:な(?!ければな|いといけ)|ませ)|すると"
    r"|する必要[はが](?:な|ありませ)|に失敗|保護|済み|な[るりら])"
)
JA_DELETE_ACTION = (
    rf"(?:(?<!スタック)(?<!スタックを)(?<!スタックの)(?:削除|消去){NOT_A_STEP}"
    r"|消(?:す(?!と|必要[はが](?:な|ありませ))|し(?:て|ます|、|$)))"
)
JA_ACTION = (
    rf"(?:(?:空に|(?<!スタック)(?<!スタックを)(?<!スタックの)(?:削除|消去)){NOT_A_STEP}"
    r"|消(?:す(?!と|必要[はが](?:な|ありませ))|し(?:て|ます|、|$)))"
)
# リソース名と動詞の間にあれば、動詞の対象はスタックとみなす。「スタックを削除する前に」などは除く
JA_STACK = r"スタック(?!(?:を|の)?削除(?:する|した)?の?(?:前|後|あと))|(?i:stack)"


class CfnLoader(yaml.BaseLoader):
    """!Ref や !Sub などの短縮記法を {"!Ref": 値} の形で読むローダー。"""


def _construct_tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {f"!{suffix}": value}


CfnLoader.add_multi_constructor("!", _construct_tag)


@dataclass(frozen=True)
class Leftover:
    """スタックを削除しても残り得るリソース。"""

    logical_id: str
    resource_type: str
    reason: str
    names: tuple = ()
    is_snapshot: bool = False
    is_retained: bool = False

    @property
    def all_names(self):
        return (self.logical_id, *self.names)


@dataclass(frozen=True)
class Candidate:
    """削除手順の漏れの候補。"""

    template: str
    leftover: Leftover
    detail: str

    def __str__(self):
        item = self.leftover
        return f"{self.template}: {item.logical_id} ({item.resource_type}): {item.reason}。{self.detail}"


def load_documents(path):
    """ファイル内のドキュメントの一覧を返す。Kubernetes のマニフェストなどは複数になる。"""
    text = path.read_text(encoding="utf-8-sig")
    suffix = path.suffix.lower()
    if suffix == ".json" or (suffix == ".template" and text.lstrip().startswith("{")):
        return [json.loads(text)]
    return list(yaml.load_all(text, Loader=CfnLoader))


def looks_like_template(path):
    """解析できないファイルに CloudFormation の記述があるか。読めないファイルは、あるものとして扱う。"""
    try:
        return bool(TEMPLATE_HINT.search(path.read_text(encoding="utf-8-sig", errors="replace")))
    except OSError:
        return True


def is_template(document):
    if not isinstance(document, dict):
        return False
    if "AWSTemplateFormatVersion" in document:
        return True
    resources = document.get("Resources")
    return isinstance(resources, dict) and any(
        isinstance(r, dict) and str(r.get("Type", "")).startswith("AWS::") for r in resources.values()
    )


def leftover_reason(resource):
    """残り得る理由と、スナップショットが残るかどうかを返す。残らなければ (None, False)。"""
    resource_type = resource["Type"]
    properties = resource.get("Properties")
    if not isinstance(properties, dict):
        properties = {}
    policy = resource.get("DeletionPolicy")

    if policy and not isinstance(policy, str):
        return "DeletionPolicy が関数で指定され、静的に判定できない", False
    if policy in ("Retain", "RetainExceptOnCreate"):
        return f"DeletionPolicy が {policy} なので、スタックを削除しても残る", False
    if policy == "Snapshot":
        return "DeletionPolicy が Snapshot なので、スナップショットが残る", True
    # RDS は DeletionPolicy を省略すると Snapshot になる (クラスターに属する DB インスタンスを除く)
    if not policy and (
        resource_type == "AWS::RDS::DBCluster"
        or (resource_type == "AWS::RDS::DBInstance" and "DBClusterIdentifier" not in properties)
    ):
        return "DeletionPolicy の省略時の既定値が Snapshot なので、スナップショットが残る", True
    if resource_type in BUCKET_TYPES:
        return "バケットにオブジェクトが残っていると、削除に失敗する", False
    if resource_type == ECR_REPOSITORY and str(properties.get("EmptyOnDelete")).lower() != "true":
        return "リポジトリにイメージが残っていると、削除に失敗する", False
    return None, False


def resource_names(resource, parameters):
    """README での呼び名になり得る文字列を返す。パラメータ参照は、パラメータ名と既定値にする。"""
    properties = resource.get("Properties")
    if not isinstance(properties, dict):
        return ()
    names = []
    for key in NAME_PROPERTIES:
        value = properties.get(key)
        if isinstance(value, dict):
            parameter = value.get("!Ref", value.get("Ref"))
            if isinstance(parameter, str) and parameter in parameters:
                names.append(parameter)
                definition = parameters[parameter]
                value = definition.get("Default") if isinstance(definition, dict) else None
        if isinstance(value, str) and value:
            names.append(value)
    return tuple(names)


def find_leftovers(document):
    """テンプレートを調べ、(残り得るリソースの一覧, 警告の一覧) を返す。"""
    resources = document.get("Resources")
    if not isinstance(resources, dict):
        return [], ["Resources がないか、マッピングではない"]
    parameters = document.get("Parameters")
    if not isinstance(parameters, dict):
        parameters = {}

    leftovers, warnings = [], []
    for logical_id, resource in resources.items():
        if not isinstance(resource, dict) or not isinstance(resource.get("Type"), str):
            warnings.append(f"{logical_id} はリソースとして解析できない")
            continue
        reason, is_snapshot = leftover_reason(resource)
        if reason:
            policy = resource.get("DeletionPolicy")
            is_retained = bool(
                policy and (not isinstance(policy, str) or policy in ("Retain", "RetainExceptOnCreate"))
            )
            names = resource_names(resource, parameters)
            leftovers.append(
                Leftover(logical_id, resource["Type"], reason, names, is_snapshot, is_retained)
            )
    return leftovers, warnings


def is_cleanup_heading(text):
    text = text.strip(" \t*_`#:：")
    text = re.sub(r"\s*[（(][^（()）]*[）)]$", "", text)  # 「削除（必須）」の補足を除く
    return bool(CLEANUP_HEADING.search(text.rstrip(" *_`")))


def parse_heading(line, next_line):
    """見出しなら (レベル, 文字列) を返す。次の行の下線で書く見出し (Setext 形式) も扱う。"""
    atx = re.match(r" {0,3}(#{1,6})\s+(.*)", line)
    if atx:
        return len(atx[1]), atx[2]
    underline = re.fullmatch(r" {0,3}(=+|-+)\s*", next_line)
    # 箇条書き・引用・表の直後の --- は、見出しの下線ではない
    if underline and line.strip() and not re.match(r"\s*(?:[-*+]\s|\d+[.)]\s|[>|]|[-=]+\s*$)", line):
        return (1 if underline[1].startswith("=") else 2), line
    return None


def cleanup_section(markdown):
    """削除の見出しから、同じか上のレベルの次の見出しまでの本文を返す。"""
    lines = markdown.splitlines()
    section = []
    section_level = None
    fence = None
    for line, next_line in zip(lines, [*lines[1:], ""]):
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
        # コードブロックの中の # はコメントなので、見出しとして扱わない
        heading = None if fence or marker else parse_heading(line, next_line)
        if heading:
            level, text = heading
            if section_level is not None and level <= section_level:
                section_level = None
            if section_level is None and is_cleanup_heading(text):
                section_level = level
        if section_level is not None:
            section.append(line)
    return "\n".join(section)


def is_generic(word, resource_type):
    """関係のない文にも出てくる語か。1 語だけの名前と、種別の一部 (DynamoDB、LogGroup など) が当たる。"""
    parts = {part.lower() for part in resource_type.split("::")}
    return bool(SINGLE_WORD.fullmatch(word)) or word.rstrip("0123456789").lower() in parts


def word_regex(words):
    # my-bucket が my-bucket-logs に一致しないように、前後の文字も見る
    alternatives = "|".join(re.escape(word) for word in words)
    return rf"(?<![A-Za-z0-9_-])(?:{alternatives})(?![A-Za-z0-9_-])"


def quoted_regex(words):
    alternatives = "|".join(re.escape(word) for word in words)
    return rf"(?<=[`'\"「])(?:{alternatives})(?=[`'\"」])"


def split_units(section):
    """削除手順を、文またはコマンドの単位に分ける。"""
    return re.split(r"[。\n]", re.sub(r"\\\n", " ", section))


def aws_service_operation(unit):
    """AWS CLI のコマンドらしい部分から、サービス名と操作名を返す。"""
    match = AWS_COMMAND.search(unit)
    if not match:
        return None, None
    tokens = [token.strip("\"'`") for token in match.group(1).split()]
    for index, token in enumerate(tokens[:-1]):
        service = token.lower()
        if service in AWS_SERVICES:
            return service, tokens[index + 1].lower()
    return None, None


def is_cleanup_command(leftover, unit, command, aws_delete):
    """コマンドが、そのリソースを実際に空にするか削除するか。"""
    target = re.search(command, unit)
    service, operation = aws_service_operation(unit)

    if leftover.resource_type in BUCKET_TYPES:
        if not target:
            return False
        if service == "s3" and operation == "rb":
            return True
        if service == "s3" and operation == "rm":
            return (not leftover.is_retained) and ("--recursive" in unit)
        return service == "s3api" and operation == "delete-bucket"

    if leftover.is_snapshot and leftover.resource_type in (RDS_INSTANCE, RDS_CLUSTER):
        if not target or service != "rds" or "--final-db-snapshot-identifier" in unit:
            return False
        if leftover.resource_type == RDS_INSTANCE:
            if operation == "delete-db-snapshot":
                return True
            return operation == "delete-db-instance" and "--skip-final-snapshot" in unit
        if operation == "delete-db-cluster-snapshot":
            return True
        return operation == "delete-db-cluster" and "--skip-final-snapshot" in unit

    return bool(aws_delete.search(unit))


def is_documented(leftover, section, others=(), is_only_one=True):
    """リソースを空にするか削除する文、またはコマンドがあるか。

    others は同じ README で扱うほかのリソースの名前。is_only_one は、同種のリソースがほかにないこと。
    """
    units = split_units(section)
    names = leftover.all_names
    specific = [name for name in names if not is_generic(name, leftover.resource_type)]
    generic = [name for name in names if is_generic(name, leftover.resource_type)]
    types = [leftover.resource_type] if is_only_one else []

    in_command = [word_regex([*names, *types])]
    in_prose = [word_regex([*specific, *types])] if specific or types else []
    if generic:
        in_prose.append(quoted_regex(generic))

    # 名前を調べて変数に入れ、その変数で削除する手順も認める
    for unit in units:
        assignment = ASSIGNMENT.match(unit)
        if assignment and re.search(in_command[0], assignment[2] or assignment[4]):
            variable = rf"\$\{{?{assignment[1] or assignment[3]}\}}?(?![A-Za-z0-9_])"
            in_command.append(variable)
            in_prose.append(variable)

    command, prose = "|".join(in_command), "|".join(in_prose)
    # 「DataBucket を確認し、LogBucket を削除する」を DataBucket の手順と数えない
    others = [name for name in others if name not in names]
    barrier = f"{JA_STACK}|{word_regex(others)}" if others else JA_STACK
    aws_delete = re.compile(
        r"(?<![A-Za-z0-9_-])aws\s(?![^;|&]*\bcloudformation\s)[^;|&]*?(?<=\s)"
        rf"(?:rm|rb|(?:batch-)?delete[a-z-]*)\s[^;|&]*?(?:{command})"
    )
    ja_action = JA_DELETE_ACTION if leftover.is_retained else JA_ACTION
    en_action = (
        "delete|remove|purge|destroy"
        if leftover.is_retained
        else "empty|delete|remove|purge|destroy"
    )
    extra_barrier = r"|オブジェクト|中身|(?i:objects?\b|contents?\b|items?\b|files?\b)" if leftover.is_retained else ""
    pre_particle = (
        r"(?:(?!(?:オブジェクト|中身|(?i:objects?\b|contents?\b|items?\b|files?\b)))[^をはもが])*?"
        if leftover.is_retained
        else r"[^をはもが]*?"
    )
    post_prose = (
        r"(?!['’]?s?\s+(?i:objects?\b|contents?\b|items?\b|files?\b))"
        if leftover.is_retained
        else ""
    )
    prose_step = re.compile(
        # DataBucket を空にする / DataBucket を削除する
        rf"(?:{prose}){pre_particle}[のをはもが:：|](?:(?!{barrier}{extra_barrier}).)*?{ja_action}"
        # Empty DataBucket / Delete DataBucket
        rf"|(?<!not )(?<!n't )(?<!-)\b(?i:{en_action})\b(?!-)"
        rf"(?:(?!(?i:stack)|[.;]\s{extra_barrier}).)*?(?:{prose}){post_prose}"
    )
    for unit in units:
        matched = is_cleanup_command(leftover, unit, command, aws_delete) or prose_step.search(unit)
        # SnapshotDb のような名前自体は、スナップショットへの言及に数えない
        if matched and (
            not leftover.is_snapshot or SNAPSHOT_WORD.search(re.sub(command, "", unit))
        ):
            return True
    return False


def missing_detail(leftover, readme, section):
    """記載なしと判定した理由を、手順書を直す人に向けて説明する。"""
    if not re.search(word_regex(leftover.all_names), section):
        return f"{readme} の削除手順に記載がない"
    target = "スナップショットを削除する" if leftover.is_snapshot else "空にする・削除する"
    detail = f"{readme} の削除手順に名前はあるが、{target}手順として読み取れない"
    logical_id = leftover.logical_id
    if is_generic(logical_id, leftover.resource_type):
        detail += f" ({logical_id} は一般的な語なので、論理 ID を指すときは `{logical_id}` のように囲む)"
    return detail


def find_cleanup(template, root):
    """(README のパス, 削除手順) を返す。

    テンプレートのディレクトリから root まで順に探し、削除の見出しがある最初の README を使う。
    どの README にも見出しがなければ、最も近い README と空文字列を返す。
    """
    nearest = None
    for directory in template.parents:
        readme = directory / "README.md"
        if readme.is_file():
            section = cleanup_section(readme.read_text(encoding="utf-8-sig"))
            if section:
                return readme, section
            nearest = nearest or readme
        if directory == root:
            break
    return nearest, ""


def iter_files(root):
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
        for name in sorted(files):
            path = Path(directory, name)
            if path.suffix.lower() in TEMPLATE_SUFFIXES:
                yield path


def check(root):
    """root 以下を検査し、(候補, 警告, 終了コードに影響しない警告, テンプレートの数) を返す。"""
    root = Path(root).resolve()

    def display(path):
        return path.relative_to(root.parent).as_posix()

    found, warnings, notices, template_count = [], [], [], 0
    for path in iter_files(root):
        try:
            documents = load_documents(path)
        except (OSError, ValueError, yaml.YAMLError) as error:
            text = f"{display(path)}: 解析できない: {' '.join(str(error).split())}"
            if looks_like_template(path):
                warnings.append(text)
            else:
                notices.append(f"{text} (CloudFormation の記述がないので、終了コードには影響しない)")
            continue
        for document in filter(is_template, documents):
            template_count += 1
            leftovers, messages = find_leftovers(document)
            warnings.extend(f"{display(path)}: {message}" for message in messages)
            if leftovers:
                readme, section = find_cleanup(path, root)
                found.extend((path, leftover, readme, section) for leftover in leftovers)

    type_counts = Counter((readme, leftover.resource_type) for _, leftover, readme, _ in found)
    names = {}
    for _, leftover, readme, _ in found:
        specific = (n for n in leftover.all_names if not is_generic(n, leftover.resource_type))
        names.setdefault(readme, set()).update(specific)

    candidates = []
    for path, leftover, readme, section in found:
        if readme is None:
            detail = "README.md が見つからない"
        elif not section:
            detail = f"{display(readme)} に削除手順の見出しがない"
        elif is_documented(
            leftover, section, sorted(names[readme]), type_counts[readme, leftover.resource_type] == 1
        ):
            continue
        else:
            detail = missing_detail(leftover, display(readme), section)
        candidates.append(Candidate(display(path), leftover, detail))
    return candidates, warnings, notices, template_count


def main(argv=None):
    parser = argparse.ArgumentParser(description="ハンズオンの削除手順の漏れを検出する")
    parser.add_argument("root", nargs="?", type=Path, default=DEFAULT_ROOT, help="検査するディレクトリ (既定: aws/)")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        parser.error(f"ディレクトリがない: {args.root}")

    candidates, warnings, notices, template_count = check(args.root)
    for warning in warnings + notices:
        print(f"警告: {warning}", file=sys.stderr)
    for candidate in candidates:
        print(f"漏れの候補: {candidate}")
    warning_count = len(warnings) + len(notices)
    print(f"テンプレート {template_count} 件を検査: 漏れの候補 {len(candidates)} 件、警告 {warning_count} 件")
    if candidates:
        return 1
    return 3 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
