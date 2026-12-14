#!/usr/bin/env python3
"""project-from-zero · 在指定项目安装、检查或卸载八个 Skill。使用 Python 3.9+。"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

VERSION = "3.0.0"
OWNER = "project-from-zero"
STAMP = ".project-from-zero.json"
SOURCE = Path(__file__).resolve().parents[2]
INSTALLED = SOURCE.name == "skills" and SOURCE.parent.name == ".agents"
SKILLS = {
    "project-orchestrator": ("references/workflow.md", "scripts/manage.py"),
    "project-design": (),
    "project-plan": ("references/overall-docs.md",),
    "stage-design": ("references/design-outline.md",),
    "stage-development": (),
    "stage-review": (),
    "stage-acceptance": ("references/acceptance-record.md", "references/real-machine-testing.md"),
    "project-delivery": (),
}

SOURCE_DIRS = {name: f"{i:02d}-{name}" for i, name in enumerate(SKILLS)}


@lru_cache(maxsize=None)
def payload(name):
    """直接读取解压目录中的 Skill 正文与配套文件。"""
    base = SOURCE / (name if INSTALLED else SOURCE_DIRS[name])
    check_directory(base)
    files = {}
    for rel in ("SKILL.md", *SKILLS[name]):
        path = base / rel
        check_directory(path.parent)
        if linked(path) or not path.is_file() or not 0 < path.stat().st_size <= 2**20:
            raise Conflict(f"请检查解压结果，文件缺失或异常  {path}")
        files[rel] = path.read_bytes()
    lines = files["SKILL.md"].decode("utf-8-sig").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise Conflict(f"缺少 Skill 头部信息  {name}")
    header = lines[1:lines.index("---", 1)]
    if f"name: {name}" not in header or not any(x.startswith("description: ") for x in header):
        raise Conflict(f"请核对 Skill 名称和描述  {name}")
    return files


def fingerprint(files):
    records = [(k, hashlib.sha256(v).hexdigest()) for k, v in sorted(files.items())]
    return hashlib.sha256(json.dumps(records, separators=(",", ":")).encode()).hexdigest()

# 旧版原始文件的指纹。只有用户选择迁移且目录内容完全一致时才接管。
LEGACY = {
    "project-orchestrator": "8c6abbbc98b00b1c252e83574d02bec9138cb9d7e0f356fbd5f969f2b25ed7f4",
    "project-plan": "777440946f67d4e8a8e77c7dd8342187bac5ba181090f7c084ab3808234f89fd",
    "stage-design": "cf9f7ecf3a6789209addb161db0d7d81dfa17010f227189d95fbc0bcc3e97111",
    "stage-development": "dc0d53784bbdda6a7a166f5ca91fbd46ecf9e26ac9b9af58c5a86caf28770a15",
    "stage-acceptance": "34912e7a1d7073c2ff200bcbf51a60092252d20c99d9d270c0bee6d020b8fcba",
    "project-delivery": "1b41d2dd527f6c11109f27f2f7a0fa248c2452cebaf2c95961913721ef815d73",
}


PREVIOUS = {
    "project-orchestrator": "982363cead51f5de1a0393032109551c19e89451aaf17876ac373496a1c3b19a",
    "project-plan": "d007375247128e35e1008435ba2e90c89ec3646eefe88040df005bfbfb305600",
    "stage-design": "5e1b6bfeda78c37fb040d7d5783e5f4406a634dcee8047f7cd1ff87d1ac2c572",
    "stage-development": "1014a70b87679a29c50c70292abe40e1e02860e042b3b025f1b78bc3d2a12bb4",
    "stage-acceptance": "bc3b403c7b284d17f4ca1ebbcc16e52032963de87a350c20419587fae7b3fc13",
    "project-delivery": "d3d2eab203538145f4c82b6758f84f5e7ffe74f5d0875dfa257ef9cf1e1d7416",
}


PREVIOUS_220 = {
    "project-delivery": "c51f2497ff0fa32c42110fe29c3bbe2dcc6d40074656da376787cef6b3c1a3ed",
    "project-orchestrator": "2574c7f86639d88abb8bdc9f3ea427d85357a8f5257d7186e5e309c374428da0",
    "project-plan": "a32c38b0c6e935f37959dec9a664ff0a8fc99018968721877b7aaa9977996a4f",
    "stage-acceptance": "c90254e98a3a61dcc4d794c2fa36cd54cf7e60589c35bc143b7f53dd46da53a1",
    "stage-design": "1e0cfbca7bfdbcdca5eceec181e322989465818769301767c869288b8ca9b9f6",
    "stage-development": "0a35ae9924aa830ac02e51ece48aa8c6d06f182a24549cde64621cd1372117cf",
}


class Conflict(Exception):
    pass


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def check_directory(path):
    if linked(path) or (path.exists() and not path.is_dir()):
        raise Conflict(f"路径不是普通目录，已停止操作  {path}")


def inspect(folder, name):
    """不跟随链接，不从清单读取任何删除路径。"""
    if linked(folder):
        return "链接"
    if not folder.exists():
        return "未安装"
    if not folder.is_dir() or folder.is_mount():
        return "同名占用"
    stamp = folder / STAMP
    record = None
    if linked(stamp):
        return "标记异常"
    if stamp.exists():
        if not stamp.is_file() or stamp.stat().st_size > 1024:
            return "标记异常"
        try:
            record = json.loads(stamp.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            return "标记异常"
        if not (isinstance(record, dict) and record.get("owner") == OWNER
                and record.get("name") == name and isinstance(record.get("hash"), str)
                and len(record["hash"]) == 64):
            return "标记异常"

    other = "本地有改动" if record else "同名占用"
    found = {}

    def collect(directory):
        for f in directory.iterdir():
            if f == stamp:
                continue
            rel = f.relative_to(folder).as_posix()
            if linked(f) or f.is_mount():
                return False
            if f.is_dir():
                if rel not in {"references", "scripts"} or not any(f.iterdir()) or not collect(f):
                    return False
            elif f.is_file() and f.stat().st_size <= 2**20 and len(found) < 12:
                found[rel] = f.read_bytes()
            else:
                return False
        return True

    if not collect(folder):
        return other
    digest = fingerprint(found)
    if not record:
        return "旧版" if digest in (LEGACY.get(name), PREVIOUS.get(name), PREVIOUS_220.get(name)) else other
    version = record.get("version")
    parts = version.split(".") if isinstance(version, str) else []
    if len(parts) != 3 or not all(p.isdecimal() and len(p) < 10 for p in parts):
        return "标记异常"
    if tuple(map(int, parts)) > tuple(map(int, VERSION.split("."))):
        return "已装更高版本"
    if digest != record["hash"]:
        return other
    if version != VERSION or (not INSTALLED and digest != fingerprint(payload(name))):
        return "可更新"
    return "已安装"


def write_skill(folder, name):
    files = payload(name)
    folder.mkdir()
    for rel, data in files.items():
        target = folder / rel
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
    record = dict(owner=OWNER, version=VERSION, name=name, hash=fingerprint(files))
    (folder / STAMP).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def apply_changes(root, skills, changes, states, install):
    """先在同一文件系统写入与核对，逐个换入。失败则恢复原目录。"""
    agents = skills.parent
    agents.mkdir(exist_ok=True)
    skills.mkdir(exist_ok=True)
    local = [n for n in changes if states[n] == "本地有改动"]
    backup = None
    if local:
        backups = root / ".project-from-zero-backups"
        check_directory(backups)
        backups.mkdir(exist_ok=True)
        backup = Path(tempfile.mkdtemp(prefix="saved-", dir=backups))
    work = Path(tempfile.mkdtemp(prefix=".project-from-zero-txn-", dir=agents))
    saved, placed = [], []
    try:
        if install:
            for name in changes:
                write_skill(work / name, name)
                if inspect(work / name, name) != "已安装":
                    raise Conflict(f"新文件校验失败  {name}")
        for name in changes:
            dest = skills / name
            if inspect(dest, name) != states[name]:
                raise Conflict(f"操作期间目录发生变化，请重试  {name}")
            if states[name] != "未安装":
                old = (backup / name) if name in local else (work / ("old-" + name))
                dest.rename(old)
                saved.append((old, dest))
                if inspect(old, name) != states[name]:
                    raise Conflict(f"文件发生变化，已停止  {name}")
            if install:
                (work / name).rename(dest)
                placed.append(dest)
    except BaseException:
        try:
            for dest in reversed(placed):
                dest.rename(work / dest.name)
            for old, dest in reversed(saved):
                if dest.exists() or linked(dest):
                    raise Conflict(f"目标被占用  {dest}")
                old.rename(dest)
        except BaseException as error:
            raise Conflict(f"请保留并检查恢复目录 {work} 和备份 {backup or '（无）'}。{error}") from error
        shutil.rmtree(work)
        raise
    if backup:
        print(f"保留了本地修改的完整目录  {backup}")
    shutil.rmtree(work)


def run(args):
    root = args.project.expanduser().resolve(strict=True)
    if INSTALLED and root != SOURCE.parent.parent:
        raise Conflict("已安装的管理程序仅管理所属项目。")
    if args.command == "install":
        if INSTALLED:
            raise Conflict("安装或更新请使用解压目录中的管理程序。")
        if root == SOURCE.parent or SOURCE.parent in root.parents:
            raise Conflict("请指定目标项目根目录，不要安装到解压目录。")
        check_directory(SOURCE)
        for name in SKILLS:
            payload(name)
    if root in (Path.home().resolve(), Path(root.anchor)):
        raise Conflict("请在具体项目内操作，不能把用户主目录或文件系统根目录作为目标。")
    agents = root / ".agents"
    skills = agents / "skills"
    for d in (root, agents, skills):
        check_directory(d)
    print(f"project-from-zero {VERSION}  ·  {root}")
    states = {n: inspect(skills / n, n) for n in SKILLS}
    if args.command == "status":
        for name, state in states.items():
            print(f"  {name:23} {state}")
        print(f"本版已安装 {list(states.values()).count('已安装')}/{len(SKILLS)}")
        return 0

    install = args.command == "install"
    allowed = {"未安装", "已安装", "可更新"}
    if install and args.migrate:
        allowed.add("旧版")
    if not install:
        allowed.add("本地有改动")
    conflicts = [n for n in SKILLS if states[n] not in allowed]
    for name in conflicts:
        print(f"  保留  {name}（{states[name]}）")
    if "已装更高版本" in states.values():
        raise Conflict("当前管理程序较旧，请用已安装的管理程序或更新版本，避免意外降级。")
    if install and conflicts:
        if "旧版" in states.values():
            print("如需迁移内容与旧包完全一致的目录，请明确选择 install --migrate。")
        raise Conflict("存在未接管或改动过的目录，本次未安装。请先核对冲突目录。")
    skip = "已安装" if install else "未安装"
    changes = [n for n, state in states.items() if state in allowed and state != skip]
    if not changes:
        print(f"全部 {len(SKILLS)} 项已是当前版本。" if install else "没有可卸载的受管技能。")
        return 0
    for name in changes:
        s = states[name]
        verb = ("安装" if s == "未安装" else "更新") if install else (
                "备份后卸载" if s == "本地有改动" else "卸载")
        print(f"  {verb}  {name}")
    if not install and "本地有改动" in states.values():
        check_directory(root / ".project-from-zero-backups")
    if args.dry_run:
        print("仅预览，未写入。")
        return 0
    apply_changes(root, skills, changes, states, install)
    if install:
        print(f"{len(SKILLS)} 个 Skill 已安装。可使用 $project-orchestrator 启动或接续项目。")
    else:
        print(f"已卸载 {len(changes)} 项。项目文档、代码和其他技能均保留。")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"{OWNER} {VERSION}")
    subs = parser.add_subparsers(dest="command", required=True)
    for cmd, msg in [("install", "安装全部或更新"), ("status", "查看状态"),
                     ("uninstall", "仅卸载当前项目中的 project-from-zero")]:
        sub = subs.add_parser(cmd, help=msg, aliases=["clean"] if cmd == "uninstall" else [])
        sub.add_argument("--project", type=Path, required=not INSTALLED,
                         default=SOURCE.parent.parent if INSTALLED else None, help="目标项目根目录")
        if cmd != "status":
            sub.add_argument("--dry-run", action="store_true", help="仅预览")
        if cmd == "install":
            sub.add_argument("--migrate", "--from-v1", action="store_true", help="接管与旧包完全一致的目录")
    args = parser.parse_args()
    try:
        return run(args)
    except (Conflict, OSError, RuntimeError, ValueError) as error:
        print(f"{OWNER}  {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
