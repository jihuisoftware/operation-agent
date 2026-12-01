"""Explicit business selection is checked by the workspace dependency on every file operation."""

from fastapi import APIRouter
from .. import business_folders as folders, folder_files, folder_library
from ..store import Store
from ..workspaces import Workspaces
from .request_errors import checked_resource

router = APIRouter()


@router.get("/workspaces/folder-choice")
def choice(name: str = "", path: str = ""):
    def inspect():
        target = folders.candidate(path or folders.suggestion(name))
        return {"path": str(target), "project": folders.project_at(target)}

    return checked_resource(inspect)


@router.get("/business-folder")
def status():
    store = Store()
    record = folders.binding(store.workspace, store.scope["business_id"])
    if not record:
        return {"folder": None}
    try:
        folders.online(record)
        problem = ""
    except (ValueError, OSError) as exc:
        problem = str(exc)
    return {
        "folder": record["path"],
        "project_id": record["project_id"],
        "problem": problem,
        "pending_writes": len(folder_files.pending_writes(store)),
        "archived": bool(store.scope["archived"] or store.scope["business_archived"]),
    }


@router.post("/business-folder")
def bind(body: dict):
    store = Store()
    checked_resource(
        lambda: folders.configure(store.workspace, store.scope["business_id"], body)
    )
    return status()


@router.get("/business-folder/files")
def files(parent: str = ""):
    return checked_resource(lambda: folder_library.browse(Store(), parent))


@router.post("/business-folder/files")
def use_file(body: dict):
    store = Store()
    if body.get("action") == "upload":
        return checked_resource(
            lambda: {"path": folder_library.upload(store, body["name"], body["data"])}
        )
    return checked_resource(
        lambda: folder_library.reference(store, body["path"], body["action"])
    )


@router.post("/business-folder/retry-writes")
def retry_writes():
    checked_resource(lambda: folder_files.retry_pending(Store()))
    return {"ok": True}


@router.get("/business-folder/private-uploads")
def private_uploads():
    with Store().connection() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT id,name FROM business_uploads ORDER BY created DESC"
            )
        ]


@router.get("/business-folder/private-uploads/{identity}")
def private_preview(identity: str):
    from .. import business_files, business_store

    def restored():
        store = Store()
        name, raw = business_store.file_data(store, identity)
        sheets = (
            list(business_files.sheets(raw))
            if name.lower().endswith(".xlsx")
            else ["CSV"]
        )
        return business_store.inspect(store, identity, sheets[0]) | {"sheets": sheets}

    return checked_resource(restored)
