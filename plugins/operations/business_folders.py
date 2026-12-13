"""Business folder ownership and the associated profile project are committed together."""

import json
import os
from pathlib import Path
import re
from tempfile import TemporaryFile
import uuid

from hermes_cli import projects_db
from hermes_constants import get_hermes_home

MARKER = ".hermes-business-id"


def component(value):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(value)).strip(" .")
    # Leave room for the version/hash and collision suffix even for multi-byte names.
    if len(text.encode()) > 160:
        suffix = Path(text).suffix
        suffix = suffix if len(suffix.encode()) <= 16 else ""
        text = text.encode()[:160 - len(suffix.encode())].decode(errors="ignore") + suffix
    if text.upper().split(".")[0] in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        text = "_" + text
    return text or "未命名"


def suggestion(name):
    return str(Path.home() / "Documents" / "运营" / component(name))


def candidate(value):
    if not isinstance(value, str) or not value.strip() or not Path(value).is_absolute():
        raise ValueError("请选择 Gateway 所在设备的绝对目录")
    path = Path(value).resolve()
    home = get_hermes_home().resolve()
    if home.parent.name == "profiles":
        home = home.parent.parent
    if (
        path == Path.home()
        or path == Path(path.anchor)
        or path.is_relative_to(home)
        or home.is_relative_to(path)
    ):
        raise ValueError("请选择独立的业务目录，系统目录不能用于业务资料")
    return path


def marker(path):
    file = path / MARKER
    if file.is_symlink():
        raise ValueError("业务目录标记无效")
    if file.exists() and (not file.is_file() or file.stat().st_size > 128):
        raise ValueError("业务目录标记无效")
    return file.read_text(encoding="utf-8-sig") if file.is_file() else None


def binding(directory, business):
    with directory.connection() as db:
        row = db.execute(
            "SELECT * FROM business_folders WHERE business_id=?", (business,)
        ).fetchone()
    return dict(row) if row else None


def online(row):
    path = Path(row["path"])
    if (
        not path.is_dir()
        or path.resolve() != path
        or marker(path) != row["business_id"]
    ):
        raise ValueError("业务文件夹离线或已移动，请重新定位文件夹")
    return path


def rooted(root, relative):
    relative = Path(relative)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or any(p.startswith(".") for p in relative.parts)
    ):
        raise ValueError("文件必须位于业务文件夹内")
    path = root / relative
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("不支持链接到其他位置的文件")
    return path


def attach_projects(db):
    with projects_db.connect_closing():
        pass  # Initialize the profile database before attaching it to the atomic binding transaction.
    db.execute(
        "ATTACH DATABASE ? AS project_store", (str(projects_db.projects_db_path()),)
    )


def project_at(path):
    with projects_db.connect_closing() as db:
        project = projects_db.find_by_primary_path(db, str(path), include_archived=True)
    return {"id": project.id, "name": project.name} if project else None


def check_location(db, path, business):
    for row in db.execute(
        "SELECT business_id,path FROM business_folders WHERE business_id!=?",
        (business,),
    ):
        other = Path(row["path"])
        if other.is_relative_to(path) or path.is_relative_to(other):
            raise ValueError("此目录与其他业务目录重叠")
    if any((parent / MARKER).exists() for parent in path.parents):
        raise ValueError("此目录位于其他业务文件夹中")
    if path.is_dir() and not marker(path):
        for base, children, files in os.walk(path):
            children[:] = [name for name in children if not name.startswith(".")]
            if MARKER in files and Path(base) != path:
                raise ValueError("所选目录包含另一个业务文件夹")
    if marker(path) not in (None, business):
        raise ValueError("此文件夹已属于其他业务")


def register_folder(db, path, business, name, project_id):
    check_location(db, path, business)
    project = projects_db.find_by_primary_path(db, str(path), include_archived=True)
    if project and (project.id != project_id or project.archived):
        raise ValueError(f"请明确选择关联已有项目「{project.name}」，或选择其他目录")
    if project_id and not project:
        raise ValueError("项目已变化，请重新检查目录")
    for other in projects_db.list_projects(db):
        if project and other.id == project.id:
            continue
        if any(Path(f.path).resolve().is_relative_to(path) for f in other.folders):
            raise ValueError("目录中包含另一个项目，请选择独立目录")
    # Only the suggested workspace hierarchy can create missing parents. Do not recreate a detached mount.
    suggested = path.parent == Path(suggestion(name)).parent
    path.mkdir(parents=suggested, exist_ok=True)
    with TemporaryFile(dir=path):
        pass
    if not marker(path):
        with (path / MARKER).open("x", encoding="utf-8") as handle:
            handle.write(business)
    return (
        project.id
        if project
        else projects_db.create_project(db, name=name, primary_path=str(path))
    )


def create(directory, body):
    name = str(body.get("name", "")).strip()
    if not name or len(name) > 120:
        raise ValueError("业务名称需要 1 至 120 个字符")
    try:
        token = uuid.UUID(str(body.get("request_id")))
    except ValueError as error:
        raise ValueError("新建业务需要有效的请求标识") from error
    from .simple_onboarding import introduction,draft_only
    brief=introduction(body)
    from .assistant_portraits import preset
    portrait=body.get("portrait")
    assistant=body.get("assistant_name","")
    style=body.get("assistant_style","")
    if portrait and (not preset(portrait) or not isinstance(assistant,str) or not isinstance(style,str)
            or len(assistant)>24 or len(style)>200):
        raise ValueError("助手资料无效")
    path = candidate(body.get("folder"))
    signature = json.dumps(
        [
            name,
            str(path),
            body.get("copy_topic"),
            body.get("project_id"),
            body.get("category", ""),
            *([portrait,assistant,style] if portrait else []),
            *([brief] if brief else []),
        ]
    )
    # Stable identities also recover a marker left after an interrupted transaction.
    with directory.connection() as db:
        db.execute(
            "INSERT OR IGNORE INTO preferences VALUES ('folder_namespace',?)",
            (uuid.uuid4().hex,),
        )
        namespace = db.execute(
            "SELECT data FROM preferences WHERE id='folder_namespace'"
        ).fetchone()[0]
    business = uuid.uuid5(token, namespace).hex
    topic = uuid.uuid5(token, "topic").hex
    from .workspace_topics import new_policy
    from .store import Store, encoded

    result = {"business_id": business, "topic_id": topic}
    old = binding(directory, business)
    if old and old["request_data"] == signature:
        return result
    policy, category = new_policy(
        directory, name, None, body.get("category", ""), body.get("copy_topic")
    )
    if brief:
        policy=draft_only(policy,brief)
    filename = f"topics/{topic}.db"
    with directory.connection() as db:
        attach_projects(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT request_data FROM business_folders WHERE request_id=?", (token.hex,)
        ).fetchone()
        if prior:
            if prior[0] != signature:
                raise ValueError("同一请求不能创建不同业务")
            return result
        if body.get("selected_existing") and not path.is_dir():
            raise ValueError("所选目录已不可用，请重新选择")
        project = register_folder(db, path, business, name, body.get("project_id"))
        Store(directory.root / filename)
        db.execute("ATTACH DATABASE ? AS new_topic", (str(directory.root / filename),))
        from .business_run import account as shared_account, select
        account = shared_account(directory, db)
        db.execute(
            "INSERT INTO businesses(id,name,category,account) VALUES (?,?,?,?)",
            (business, name, category, account),
        )
        db.execute(
            "INSERT INTO topics(id,business_id,name,file) VALUES (?,?,?,?)",
            (topic, business, name, filename),
        )
        db.execute(
            "UPDATE new_topic.settings SET version=0,data=? WHERE id=1",
            (encoded(policy),),
        )
        db.execute(
            "INSERT INTO business_folders VALUES (?,?,?,?,?)",
            (business, str(path), project, token.hex, signature),
        )
        if portrait:
            from .business_assistant import KEY
            from .operator_memory import save
            from .policy import now_iso
            save(db,business,"operator_setting",dict(id=KEY,revision=1,name=assistant.strip(),
                avatar="",portrait=portrait,style=style.strip(),created=now_iso()))
        select(directory, db, business, body.get("expected_epoch"))
    return result


def configure(directory, business, body):
    path = candidate(body.get("folder"))
    with directory.connection() as db:
        attach_projects(db)
        db.execute("BEGIN IMMEDIATE")
        record = db.execute(
            "SELECT name,archived FROM businesses WHERE id=?", (business,)
        ).fetchone()
        if not record or record["archived"]:
            raise ValueError("业务不存在或已归档")
        old = db.execute(
            "SELECT * FROM business_folders WHERE business_id=?", (business,)
        ).fetchone()
        if old and old["path"] == str(path):
            online(old)
            return
        if old:
            check_location(db, path, business)
            if (
                marker(path) != business
                or Path(old["path"]).is_dir()
                and marker(Path(old["path"])) == business
            ):
                raise ValueError("请先移动原业务目录，再选择带有原业务标记的目录")
            with TemporaryFile(dir=path):
                pass
            project = projects_db.find_by_primary_path(
                db, str(path), include_archived=True
            )
            if project and project.id != old["project_id"]:
                raise ValueError("目标目录已属于其他项目")
            if not db.execute(
                "UPDATE project_folders SET path=? WHERE project_id=? AND path=? AND is_primary=1",
                (str(path), old["project_id"], old["path"]),
            ).rowcount:
                raise ValueError("关联项目主目录已变化，请先恢复项目绑定")
            db.execute(
                "UPDATE projects SET primary_path=? WHERE id=?",
                (str(path), old["project_id"]),
            )
            db.execute(
                "UPDATE business_folders SET path=? WHERE business_id=?",
                (str(path), business),
            )
        else:
            if body.get("selected_existing") and not path.is_dir():
                raise ValueError("所选目录已不可用，请重新选择")
            project = register_folder(
                db, path, business, record["name"], body.get("project_id")
            )
            db.execute(
                "INSERT INTO business_folders VALUES (?,?,?,NULL,?)",
                (business, str(path), project, ""),
            )
