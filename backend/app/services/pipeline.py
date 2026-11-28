"""跨模块业务流水线：技艺传承链追溯、作品认证链、模块关联查询和写入。
所有操作基于内存 store，无外部依赖。
"""
from __future__ import annotations

from typing import Any

from app.store import store


# ── 单模块引用字段读取 ──────────────────────────────────────────

def _all_by_field(module: str, field: str, value: Any) -> list[dict[str, Any]]:
    """在某个模块中按字段值查找所有匹配记录。"""
    return [row for row in store.rows(module) if str(row.get(field, "")) == str(value)]


# ── 门类引用解析与校验（唯一的解析/校验入口）─────────────────────
#
# 门类的身份由「登记编号」唯一确定，名称只用于展示。
# 传编号时按编号取行；只给名称时要求名称在库中唯一，同名多行视为无法唯一定位。
# 找不到一律沿用原来的拒绝行为，不做任何猜测或替代。

CATEGORY_MODULE = "craft_category"


def _category_number(row: dict[str, Any]) -> str:
    return str(row.get("登记编号", "")).strip()


def _category_name(row: dict[str, Any]) -> str:
    return str(row.get("门类名称", ""))


def _dup_message(duplicates: list[dict[str, Any]]) -> str:
    return "、".join(
        f"{_category_name(row)}（{_category_number(row)}）" for row in duplicates
    )


def resolve_craft_category(
    craft_category_id: int | None = None,
    name: str | None = None,
    registration_no: str | None = None,
    *,
    require_effective: bool = False,
    check_name: bool = True,
) -> dict[str, Any]:
    """解析门类引用并完成认定时的校验，所有门类引用都走这里。

    门类的身份由登记编号唯一确定，名称只用于展示：
    - 给了 `registration_no` 就按编号定位；同时给了 id 时两者必须指向同一行。
    - 只给名称：名称必须能把门类唯一定位，同名多行时不选任何一行，交由调用方拒绝。
    - 只给 id 或不给：保持原有的按 id 查找行为，找不到沿用原拒绝。
    - `require_effective`：认定类办理额外要求门类当前仍是「已确认」。
    - `check_name`: 内部核实既有引用（如已签发回执）时不再拿旧名称重判。

    成功返回定位到的 `category` 行；失败返回 `code` 说明拒绝依据。
    """
    entry_id = int(craft_category_id) if craft_category_id else None
    number = str(registration_no or "").strip()
    label = str(name or "").strip()

    by_number: dict[str, Any] | None = None
    if number:
        for row in store.rows(CATEGORY_MODULE):
            if _category_number(row) == number:
                by_number = row
                break
        if by_number is None:
            return {"ok": False, "message": f"登记编号 {number} 对应的技艺分类不存在", "code": "category_not_found"}

    if entry_id is not None:
        category = store.find(CATEGORY_MODULE, entry_id)
        if category is None:
            return {"ok": False, "message": f"技艺分类 {entry_id} 不存在", "code": "category_not_found"}
        if by_number is not None and _category_number(category) != number:
            return {
                "ok": False,
                "code": "category_mismatch",
                "message": f"技艺分类 {entry_id} 的登记编号与 {number} 不一致",
            }
    elif by_number is not None:
        category = by_number
    elif label:
        matches = [row for row in store.rows(CATEGORY_MODULE) if _category_name(row) == label]
        if not matches:
            return {"ok": False, "message": f"技艺分类 {label} 不存在", "code": "category_not_found"}
        if len(matches) > 1:
            return {
                "ok": False,
                "code": "category_ambiguous",
                "duplicates": [_category_number(row) for row in matches],
                "message": f"门类名称「{label}」对应多个登记编号：{_dup_message(matches)}，请指定编号",
            }
        category = matches[0]
    else:
        return {"ok": False, "message": "未能解析技艺门类引用", "code": "category_not_found"}

    if check_name and label and _category_name(category) != label:
        return {
            "ok": False,
            "code": "category_mismatch",
            "message": f"门类名称「{label}」与登记的「{_category_name(category)}」不一致",
        }
    if require_effective and category.get("status") != "已确认":
        return {
            "ok": False,
            "message": (
                f"技艺门类 {_category_name(category)}（{_category_number(category)}）"
                f"未处于已确认状态，当前为{category.get('status')}"
            ),
            "code": "category_ineffective",
        }
    return {"ok": True, "category": category}


def _category_ref(category: dict[str, Any]) -> dict[str, Any]:
    """门类引用的成对快照：登记编号 + 门类名称。"""
    return {
        "门类ID": category["id"],
        "门类名称": _category_name(category),
        "门类编号": _category_number(category),
    }


def _resolve_for_set(
    craft_category_id: int | None,
    name: str | None,
    registration_no: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """关联门类的普通引用：沿用 id/名称行为，额外允许按编号定位。"""
    resolved = resolve_craft_category(craft_category_id, name, registration_no)
    if not resolved["ok"]:
        return None, resolved
    return resolved["category"], None


# ── 跨模块业务操作 ───────────────────────────────────────────────

def _category_hint(
    craft_category_id: int | None, name: str | None, registration_no: str | None
) -> dict[str, Any] | None:
    """把调用方给出的编号/名称解析成门类引用；三者都没给时返回 None。"""
    if craft_category_id or name or registration_no:
        return resolve_craft_category(craft_category_id, name, registration_no)
    return None


def set_artisan_craft_category(
    artisan_id: int,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
) -> dict[str, Any]:
    """传承人关联技艺分类：编号与名称各自可查，一起写入成对引用。"""
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    category, error = _resolve_for_set(craft_category_id, craft_category_name, craft_category_no)
    if error:
        return error
    artisan.update(_category_ref(category))
    artisan["所属门类"] = _category_name(category)
    return {"ok": True, "message": f"传承人 {artisan.get('姓名')} 已关联技艺门类 {_category_name(category)}", "entry": artisan}


def set_apprentice_artisan(apprentice_id: int, artisan_id: int) -> dict[str, Any]:
    """学徒关联传承人：学徒拜在某传承人门下。"""
    apprentice = store.find("apprentice", apprentice_id)
    if apprentice is None:
        return {"ok": False, "message": f"学徒 {apprentice_id} 不存在"}
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    apprentice["师傅ID"] = artisan_id
    apprentice["师傅姓名"] = artisan.get("姓名", "")
    return {"ok": True, "message": f"学徒 {apprentice.get('学徒姓名')} 已拜师 {artisan.get('姓名')}", "entry": apprentice}


def set_skill_card_category(
    skill_card_id: int,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
) -> dict[str, Any]:
    """技艺图谱引用技艺分类：每个技艺卡片归入特定门类。"""
    card = store.find("skill_card", skill_card_id)
    if card is None:
        return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
    category, error = _resolve_for_set(craft_category_id, craft_category_name, craft_category_no)
    if error:
        return error
    card.update(_category_ref(category))
    card["所属门类"] = _category_name(category)
    return {"ok": True, "message": f"技艺 {card.get('技艺名称')} 已归入门类 {_category_name(category)}", "entry": card}


def set_raw_material_skill(raw_material_id: int, skill_card_id: int) -> dict[str, Any]:
    """原材料关联技艺图谱：原料服务于特定技艺。"""
    material = store.find("raw_material", raw_material_id)
    if material is None:
        return {"ok": False, "message": f"原料 {raw_material_id} 不存在"}
    card = store.find("skill_card", skill_card_id)
    if card is None:
        return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
    material["服务技艺ID"] = skill_card_id
    material["服务技艺名称"] = card.get("技艺名称", "")
    return {"ok": True, "message": f"原料 {material.get('原料名称')} 已关联技艺 {card.get('技艺名称')}", "entry": material}


def set_tooling_skill(tooling_id: int, skill_card_id: int) -> dict[str, Any]:
    """工具器械关联技艺图谱。"""
    tool = store.find("tooling", tooling_id)
    if tool is None:
        return {"ok": False, "message": f"工具 {tooling_id} 不存在"}
    card = store.find("skill_card", skill_card_id)
    if card is None:
        return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
    tool["关联技艺ID"] = skill_card_id
    tool["关联技艺名称"] = card.get("技艺名称", "")
    return {"ok": True, "message": f"工具 {tool.get('工具名称')} 已关联技艺 {card.get('技艺名称')}", "entry": tool}


def set_creation_work_relations(creation_work_id: int, skill_card_id: int, artisan_id: int) -> dict[str, Any]:
    """作品创作关联技艺图谱和传承人：谁用什么技艺创作了什么。"""
    work = store.find("creation_work", creation_work_id)
    if work is None:
        return {"ok": False, "message": f"作品 {creation_work_id} 不存在"}
    card = store.find("skill_card", skill_card_id)
    if card is None:
        return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    work["技艺ID"] = skill_card_id
    work["技艺名称"] = card.get("技艺名称", "")
    work["创作者ID"] = artisan_id
    work["创作者姓名"] = artisan.get("姓名", "")
    return {"ok": True, "message": f"作品 {work.get('作品名称')} 已关联技艺 {card.get('技艺名称')} 与传承人 {artisan.get('姓名')}", "entry": work}


def set_authentication_work(authentication_id: int, creation_work_id: int) -> dict[str, Any]:
    """作品认证关联作品：认证针对特定作品。"""
    auth = store.find("authentication", authentication_id)
    if auth is None:
        return {"ok": False, "message": f"认证 {authentication_id} 不存在"}
    work = store.find("creation_work", creation_work_id)
    if work is None:
        return {"ok": False, "message": f"作品 {creation_work_id} 不存在"}
    auth["作品ID"] = creation_work_id
    auth["作品名称"] = work.get("作品名称", "")
    return {"ok": True, "message": f"认证 {auth.get('认证类型')} 已关联作品 {work.get('作品名称')}", "entry": auth}


def set_exhibition_relations(exhibition_id: int, creation_work_ids: list[int], artisan_ids: list[int]) -> dict[str, Any]:
    """展览策划关联作品和传承人。"""
    exh = store.find("exhibition", exhibition_id)
    if exh is None:
        return {"ok": False, "message": f"展览 {exhibition_id} 不存在"}
    exh["展品ID列表"] = creation_work_ids
    exh["传承人ID列表"] = artisan_ids
    works = [store.find("creation_work", wid) for wid in creation_work_ids]
    artisans = [store.find("artisan", aid) for aid in artisan_ids]
    exh["展品名称"] = [w.get("作品名称") if w else "?" for w in works]
    exh["参展传承人"] = [a.get("姓名") if a else "?" for a in artisans]
    return {"ok": True, "message": f"展览 {exh.get('展览主题')} 已关联 {len(creation_work_ids)} 件作品与 {len(artisan_ids)} 位传承人", "entry": exh}


def set_training_plan_relations(training_plan_id: int, workshop_id: int, artisan_id: int) -> dict[str, Any]:
    """培训方案关联传习所和传承人。"""
    plan = store.find("training_plan", training_plan_id)
    if plan is None:
        return {"ok": False, "message": f"培训方案 {training_plan_id} 不存在"}
    ws = store.find("workshop", workshop_id)
    if ws is None:
        return {"ok": False, "message": f"传习所 {workshop_id} 不存在"}
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    plan["传习所ID"] = workshop_id
    plan["传习所名称"] = ws.get("场所名称", "")
    plan["师傅ID"] = artisan_id
    plan["师傅姓名"] = artisan.get("姓名", "")
    return {"ok": True, "message": f"培训方案 {plan.get('课程名称')} 已关联传习所与传承人", "entry": plan}


def set_field_survey_category(
    field_survey_id: int,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
) -> dict[str, Any]:
    """田野调查关联技艺分类。"""
    survey = store.find("field_survey", field_survey_id)
    if survey is None:
        return {"ok": False, "message": f"田野调查 {field_survey_id} 不存在"}
    category, error = _resolve_for_set(craft_category_id, craft_category_name, craft_category_no)
    if error:
        return error
    survey["技艺门类ID"] = category["id"]
    survey["技艺门类名称"] = _category_name(category)
    survey["技艺门类编号"] = _category_number(category)
    return {"ok": True, "message": f"田野调查 {survey.get('调查地点')} 已关联门类 {_category_name(category)}", "entry": survey}


def set_digitization_skill(digitization_id: int, skill_card_id: int) -> dict[str, Any]:
    """数字化采集关联技艺图谱。"""
    digi = store.find("digitization", digitization_id)
    if digi is None:
        return {"ok": False, "message": f"数字化采集 {digitization_id} 不存在"}
    card = store.find("skill_card", skill_card_id)
    if card is None:
        return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
    digi["技艺ID"] = skill_card_id
    digi["技艺名称"] = card.get("技艺名称", "")
    return {"ok": True, "message": f"数字化采集 {digi.get('资源类型')} 已关联技艺 {card.get('技艺名称')}", "entry": digi}


def set_ip_right_relations(ip_right_id: int, creation_work_id: int | None = None, skill_card_id: int | None = None) -> dict[str, Any]:
    """知识产权关联作品或技艺。"""
    ipr = store.find("ip_right", ip_right_id)
    if ipr is None:
        return {"ok": False, "message": f"知识产权 {ip_right_id} 不存在"}
    if creation_work_id:
        work = store.find("creation_work", creation_work_id)
        if work is None:
            return {"ok": False, "message": f"作品 {creation_work_id} 不存在"}
        ipr["作品ID"] = creation_work_id
        ipr["作品名称"] = work.get("作品名称", "")
    if skill_card_id:
        card = store.find("skill_card", skill_card_id)
        if card is None:
            return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
        ipr["技艺ID"] = skill_card_id
        ipr["技艺名称"] = card.get("技艺名称", "")
    return {"ok": True, "message": f"知识产权 {ipr.get('权利类型')} 已关联相应实体", "entry": ipr}


def set_evaluation_relations(
    evaluation_id: int,
    artisan_id: int | None = None,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
) -> dict[str, Any]:
    """传承评估关联传承人或技艺分类。"""
    ev = store.find("evaluation", evaluation_id)
    if ev is None:
        return {"ok": False, "message": f"评估 {evaluation_id} 不存在"}
    if artisan_id:
        artisan = store.find("artisan", artisan_id)
        if artisan is None:
            return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
        ev["传承人ID"] = artisan_id
        ev["传承人姓名"] = artisan.get("姓名", "")
    if craft_category_id or craft_category_name or craft_category_no:
        category, error = _resolve_for_set(
            craft_category_id, craft_category_name, craft_category_no)
        if error:
            return error
        ev["门类ID"] = category["id"]
        ev["门类名称"] = _category_name(category)
        ev["门类编号"] = _category_number(category)
    return {"ok": True, "message": f"评估 {ev.get('评估对象')} 已关联相应实体", "entry": ev}


def set_emer_rescue_category(
    emer_rescue_id: int,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
) -> dict[str, Any]:
    """濒危抢救关联技艺分类。"""
    rescue = store.find("emer_rescue", emer_rescue_id)
    if rescue is None:
        return {"ok": False, "message": f"濒危抢救 {emer_rescue_id} 不存在"}
    category, error = _resolve_for_set(craft_category_id, craft_category_name, craft_category_no)
    if error:
        return error
    rescue["门类ID"] = category["id"]
    rescue["门类名称"] = _category_name(category)
    rescue["门类编号"] = _category_number(category)
    return {"ok": True, "message": f"濒危抢救 {rescue.get('濒危等级')} 已关联门类 {_category_name(category)}", "entry": rescue}


# ── 认定归类回执与认定签发 ──────────────────────────────────────
#
# 认定员处理一笔认定时先「受理」，受理时把门类解析成回执里固定的
# 「门类编号 + 门类名称」；正式「签发」时才再次校验门类仍然有效，
# 并把真正办结时的门类依据写进回执。回执按受理号存放：
#   - 已签发的受理号重投，直接返回原回执，不再当成新认定重签；
#   - 未签发的受理号重投，返回仍在办理的原回执；
#   - 同样的「门类名称 + 门类编号」但换一个受理号，会重新受理，
#     并依据门类生效时间判断是正常通过还是与撤回冲突。

ACCEPTANCE_ACTION = "受理认定"
OFFICIAL_ACTION = "认定传承人"
ISSUED_STATUS = "已确认"


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _values_of(payload: dict[str, Any]) -> dict[str, Any]:
    values = dict(payload.get("values") or {})
    for key, value in payload.items():
        if key not in {"action", "remark", "values"}:
            values.setdefault(key, value)
    return values


def _pick(values: dict[str, Any], *names: str) -> Any:
    for name in names:
        if values.get(name) not in (None, ""):
            return values[name]
    return None


def _receipt_key(receipt: dict[str, Any]) -> str:
    return str(receipt["受理号"])


def _issued(receipt: dict[str, Any]) -> bool:
    return bool(receipt.get("签发"))


def _acceptance_no(acceptance_no: str | None, artisan: dict[str, Any]) -> str:
    given = str(acceptance_no or "").strip()
    if given:
        return given
    certificate = str(artisan.get("登记编号") or "").strip()
    if certificate:
        return f"{certificate}-ACC"
    return f"ARTI-{int(artisan['id']):04d}-ACC"


def _registration_no(entry: dict[str, Any]) -> str | None:
    """档案/门类上记录的门类登记编号（门类行用「登记编号」，档案用「门类编号」）。"""
    for field in ("门类编号", "登记编号"):
        value = str(entry.get(field) or "").strip()
        if value:
            return value
    return None


def _category_snapshot(receipt: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    return {
        "门类ID": receipt.get(f"{prefix}门类ID"),
        "门类名称": receipt.get(f"{prefix}门类名称"),
        "门类编号": receipt.get(f"{prefix}门类编号"),
    }


def get_recognition_receipt(acceptance_no: str) -> dict[str, Any]:
    """按受理号取认定回执；已签发的回执带上门类依据供核实。"""
    number = str(acceptance_no or "").strip()
    receipt = store.receipt(number) if number else None
    if receipt is None:
        return {"ok": False, "message": f"受理号 {number or '（空）'} 的认定回执不存在"}
    issued_category = None
    if _issued(receipt):
        issued_category = resolve_craft_category(
            _to_int(receipt.get("签发门类ID")),
            receipt.get("签发门类名称"),
            receipt.get("签发门类编号"),
            check_name=False,
        )
        if issued_category["ok"]:
            row = issued_category["category"]
            issued_category = {
                "门类ID": row["id"],
                "门类名称": _category_name(row),
                "门类编号": _category_number(row),
            }
        else:
            issued_category = _category_snapshot(receipt, "签发")
    return {
        "ok": True,
        "issued": _issued(receipt),
        "status": receipt.get("办理状态"),
        "receipt": receipt,
        "category": _category_snapshot(receipt),
        "issued_category": issued_category,
    }


def list_recognition_receipts(issued: bool | None = None) -> dict[str, Any]:
    receipts = sorted(store.receipts(), key=_receipt_key)
    if issued is not None:
        receipts = [r for r in receipts if _issued(r) is issued]
    return {"ok": True, "total": len(receipts), "receipts": receipts}


def accept_recognition(
    artisan_id: int,
    *,
    acceptance_no: str | None = None,
    craft_category_id: int | None = None,
    craft_category_name: str | None = None,
    craft_category_no: str | None = None,
    remark: str | None = None,
) -> dict[str, Any]:
    """受理一笔认定：把门类引用解析成回执并固定下来。"""
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    number = _acceptance_no(acceptance_no, artisan)
    existing = store.receipt(number)
    if existing is not None:
        if existing.get("传承人ID") not in (None, artisan["id"]):
            return {
                "ok": False,
                "message": f"受理号 {number} 属于传承人 {existing.get('传承人姓名')}，不能用于当前档案",
            }
        return {
            "ok": True,
            "replayed": True,
            "issued": _issued(existing),
            "message": (
                f"受理号 {number} 已签发，返回原认定回执"
                if _issued(existing) else f"受理号 {number} 正在办理，返回原认定回执"
            ),
            "receipt": existing,
        }

    hint = _category_hint(craft_category_id, craft_category_name, craft_category_no)
    if hint is not None:
        if not hint["ok"]:
            return hint
        category = hint["category"]
    else:
        # 既没给编号也没给名称：沿用档案原先关联门类里的登记编号。
        stored_no = _registration_no(artisan)
        if stored_no:
            hint = resolve_craft_category(None, None, stored_no)
            if not hint["ok"]:
                return hint
            category = hint["category"]
        else:
            category = None
        if category is None:
            return {"ok": False, "message": "未提供认定归类门类，无法受理", "code": "category_not_found"}
    receipt = {
        "受理号": number,
        "传承人ID": artisan["id"],
        "传承人姓名": artisan.get("姓名"),
        "门类ID": category["id"],
        "门类名称": _category_name(category),
        "门类编号": _category_number(category),
        "受理门类生效状态": category.get("status"),
        "受理门类ID": category["id"],
        "受理门类名称": _category_name(category),
        "受理门类编号": _category_number(category),
        "签发": False,
        "办理状态": "待签发",
        "受理人": artisan.get("负责人"),
        "认定ID": None,
        "签发门类ID": None,
        "签发门类名称": None,
        "签发门类编号": None,
        "认定状态": None,
        "备注": remark,
    }
    store.put_receipt(receipt)
    artisan["受理号"] = number
    return {
        "ok": True,
        "replayed": False,
        "issued": False,
        "message": f"传承人 {artisan.get('姓名')} 的认定已受理，受理号 {number}",
        "receipt": receipt,
        "entry": artisan,
    }


def issue_recognition(artisan_id: int, acceptance_no: str | None = None) -> dict[str, Any]:
    """依据受理号正式签发认定，签发前重新校验门类仍然有效。"""
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    number = str(acceptance_no or "").strip()
    receipt = store.receipt(number) if number else None
    if receipt is None:
        # 受理号缺失时，退回档案上最近一次受理留下的受理号。
        number = str(artisan.get("受理号") or "").strip()
        receipt = store.receipt(number) if number else None
    if receipt is None:
        return {"ok": False, "message": f"受理号 {number or '（空）'} 的认定回执不存在"}
    if receipt.get("传承人ID") not in (None, artisan["id"]):
        return {
            "ok": False,
            "message": f"受理号 {number} 属于传承人 {receipt.get('传承人姓名')}，不能用于当前档案",
        }
    if _issued(receipt):
        return {
            "ok": True,
            "replayed": True,
            "issued": True,
            "message": f"受理号 {number} 已签发，返回原认定回执",
            "receipt": receipt,
        }

    resolved = resolve_craft_category(
        _to_int(receipt.get("门类ID")),
        receipt.get("门类名称"),
        receipt.get("门类编号"),
        require_effective=True,
        check_name=False,
    )
    if not resolved["ok"]:
        code = resolved.get("code")
        if code == "category_ineffective":
            return {
                "ok": False,
                "receipt": receipt,
                "message": (
                    f"受理号 {number} 的门类 {receipt.get('门类名称')}"
                    f"（{receipt.get('门类编号')}）在签发前已撤回，无法签发"
                ),
            }
        return resolved

    category = resolved["category"]
    artisan["status"] = ISSUED_STATUS
    artisan["pending"] = False
    artisan["abnormal"] = False
    artisan["门类ID"] = category["id"]
    artisan["所属门类"] = _category_name(category)
    artisan["认定受理号"] = number
    receipt.update({
        "签发": True,
        "办理状态": "已签发",
        "签发门类ID": category["id"],
        "签发门类名称": _category_name(category),
        "签发门类编号": _category_number(category),
        "认定ID": artisan["id"],
        "认定状态": ISSUED_STATUS,
    })
    return {
        "ok": True,
        "replayed": False,
        "issued": True,
        "message": f"传承人 {artisan.get('姓名')} 的认定已签发",
        "receipt": receipt,
        "entry": artisan,
    }


def handle_acceptance(payload: dict[str, Any]) -> dict[str, Any]:
    """跨模块动作「受理认定」的入口：受理 / 签发都按受理号落到回执上。"""
    values = _values_of(payload)
    artisan_id = _to_int(_pick(values, "artisan_id", "传承人ID", "档案ID", "archives_id", "entry_id"))
    if artisan_id is None:
        return {"ok": False, "message": "缺少传承人档案编号"}
    acceptance_no = _pick(values, "受理号", "受理编号", "acceptance_no")
    acceptance_no = str(acceptance_no).strip() if acceptance_no not in (None, "") else None
    category_id = _to_int(_pick(values, "craft_category_id", "门类ID", "category_id"))
    name = _pick(values, "craft_category_name", "门类名称", "category_name")
    category_no = _pick(values, "craft_category_no", "门类编号", "craft_category_number",
                        "category_no", "登记编号")
    name = str(name).strip() if name not in (None, "") else None
    category_no = str(category_no).strip() if category_no not in (None, "") else None

    # 重投：只要受理号已经存在，无论门类参数能否再解析出来，都返回原回执。
    if acceptance_no and store.receipt(acceptance_no) is not None:
        existing = store.receipt(acceptance_no)
        if existing.get("传承人ID") not in (None, artisan_id):
            return {
                "ok": False,
                "message": f"受理号 {acceptance_no} 属于传承人 {existing.get('传承人姓名')}，不能用于当前档案",
            }
        if payload.get("action") == OFFICIAL_ACTION and not _issued(existing):
            return issue_recognition(artisan_id, acceptance_no)
        return {
            "ok": True,
            "replayed": True,
            "issued": _issued(existing),
            "message": (
                f"受理号 {acceptance_no} 已签发，返回原认定回执"
                if _issued(existing) else f"受理号 {acceptance_no} 正在办理，返回原认定回执"
            ),
            "receipt": existing,
        }

    if payload.get("action") == OFFICIAL_ACTION:
        return _issue_or_plain(
            artisan_id, acceptance_no, category_id, name, category_no,
            payload.get("remark"))

    return accept_recognition(
        artisan_id,
        acceptance_no=acceptance_no,
        craft_category_id=category_id,
        craft_category_name=name,
        craft_category_no=category_no,
    )


def _issue_or_plain(
    artisan_id: int,
    acceptance_no: str | None,
    category_id: int | None,
    name: str | None,
    category_no: str | None,
    remark: str | None = None,
) -> dict[str, Any]:
    """签发认定：有受理号（或档案上已有回执）走回执，否则可在带门类参数时先受理再签发。"""
    artisan = store.find("artisan", artisan_id)
    if artisan is None:
        return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
    existing_no = str(acceptance_no or artisan.get("受理号") or "").strip()
    if acceptance_no or (existing_no and store.receipt(existing_no) is not None):
        return issue_recognition(artisan_id, acceptance_no or existing_no)
    if category_id or name or category_no:
        accepted = accept_recognition(
            artisan_id,
            craft_category_id=category_id,
            craft_category_name=name,
            craft_category_no=category_no,
            remark=remark,
        )
        if not accepted["ok"]:
            return accepted
        return issue_recognition(artisan_id, accepted["receipt"]["受理号"])
    # 没有任何归类受理依据时，认定员从档案直接确认，沿用原状态流转。
    return {"ok": False, "code": "no_receipt", "message": "未找到认定归类回执"}


def dispatch_receipt_action(action: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """档案上可执行的认定动作：受理认定、认定传承人（无回执时按普通认定办）。"""
    if action not in {ACCEPTANCE_ACTION, OFFICIAL_ACTION}:
        return None
    body = dict(payload)
    body["action"] = action
    return handle_acceptance(body)


def heritage_chain(skill_card_id: int | None = None, artisan_id: int | None = None) -> dict[str, Any]:
    """技艺传承链追溯：从技艺或传承人出发，追溯完整的传承链路。
    
    返回：技艺门类 → 传承人 → 学徒 → 作品 → 认证 的完整链条信息。
    """
    chain: dict[str, Any] = {"nodes": [], "edges": []}
    nodes = chain["nodes"]
    edges = chain["edges"]

    # 从 skill_card 出发
    if skill_card_id:
        card = store.find("skill_card", skill_card_id)
        if card is None:
            return {"ok": False, "message": f"技艺卡片 {skill_card_id} 不存在"}
        nodes.append({"type": "skill_card", "id": card["id"], "label": card.get("技艺名称", ""), "data": card})

        # 查找技艺门类
        category_id = card.get("门类ID")
        if category_id:
            category = store.find("craft_category", int(category_id))
            if category:
                nodes.append({"type": "craft_category", "id": category["id"], "label": _category_name(category), "number": _category_number(category), "data": category})
                edges.append({"from": f"craft_category_{category['id']}", "to": f"skill_card_{card['id']}", "label": "归入门类"})

        # 查找关联的传承人（通过作品和原材料反向查）
        works = [row for row in store.rows("creation_work") if str(row.get("技艺ID", "")) == str(skill_card_id)]

    # 从 artisan 出发
    if artisan_id:
        artisan = store.find("artisan", artisan_id)
        if artisan is None:
            return {"ok": False, "message": f"传承人 {artisan_id} 不存在"}
        nodes.append({"type": "artisan", "id": artisan["id"], "label": artisan.get("姓名", ""), "data": artisan})

        # 查找门类
        category_id = artisan.get("门类ID")
        if category_id:
            category = store.find("craft_category", int(category_id))
            if category:
                existing = any(n.get("id") == category["id"] and n.get("type") == "craft_category" for n in nodes)
                if not existing:
                    nodes.append({"type": "craft_category", "id": category["id"], "label": _category_name(category), "number": _category_number(category), "data": category})
                edges.append({"from": f"craft_category_{category['id']}", "to": f"artisan_{artisan['id']}", "label": "所属门类"})

        # 查找学徒
        apprentices = _all_by_field("apprentice", "师傅ID", artisan_id)
        for app in apprentices:
            nodes.append({"type": "apprentice", "id": app["id"], "label": app.get("学徒姓名", ""), "data": app})
            edges.append({"from": f"artisan_{artisan['id']}", "to": f"apprentice_{app['id']}", "label": "收徒"})

        # 查找作品
        works = _all_by_field("creation_work", "创作者ID", artisan_id)
        for w in works:
            existing_w = any(n.get("id") == w["id"] and n.get("type") == "creation_work" for n in nodes)
            if not existing_w:
                nodes.append({"type": "creation_work", "id": w["id"], "label": w.get("作品名称", ""), "data": w})
            edges.append({"from": f"artisan_{artisan['id']}", "to": f"creation_work_{w['id']}", "label": "创作"})

    return {"ok": True, "chain": chain}


def module_overview_with_refs() -> dict[str, Any]:
    """返回带跨模块引用信息的总览。"""
    overview = store.overview()
    cross_links = {
        "artisan_with_category": sum(1 for r in store.rows("artisan") if r.get("门类ID")),
        "apprentice_with_artisan": sum(1 for r in store.rows("apprentice") if r.get("师傅ID")),
        "skill_card_with_category": sum(1 for r in store.rows("skill_card") if r.get("门类ID")),
        "raw_material_with_skill": sum(1 for r in store.rows("raw_material") if r.get("服务技艺ID")),
        "tooling_with_skill": sum(1 for r in store.rows("tooling") if r.get("关联技艺ID")),
        "creation_work_with_relations": sum(1 for r in store.rows("creation_work") if r.get("技艺ID") and r.get("创作者ID")),
        "authentication_with_work": sum(1 for r in store.rows("authentication") if r.get("作品ID")),
    }
    overview["cross_links"] = cross_links
    return overview


# ── 批量关联预置数据（一次调用建立所有种子数据间的引用）─────────

def bootstrap_cross_references() -> dict[str, Any]:
    """为种子数据批量建立跨模块引用关系。"""
    results = []

    # artisan[1-3] → craft_category[1-3]
    for i in (1, 2, 3):
        r = set_artisan_craft_category(i, i)
        results.append(r)

    # apprentice[1-3] → artisan[1-3]
    for i in (1, 2, 3):
        r = set_apprentice_artisan(i, i)
        results.append(r)

    # skill_card[1-3] → craft_category[1-3]
    for i in (1, 2, 3):
        r = set_skill_card_category(i, i)
        results.append(r)

    # raw_material[1-3] → skill_card[1-3]
    for i in (1, 2, 3):
        r = set_raw_material_skill(i, i)
        results.append(r)

    # tooling[1-3] → skill_card[1-3]
    for i in (1, 2, 3):
        r = set_tooling_skill(i, i)
        results.append(r)

    # creation_work[1-3] → skill_card[1-3] + artisan[1-3]
    for i in (1, 2, 3):
        r = set_creation_work_relations(i, i, i)
        results.append(r)

    # authentication[1-3] → creation_work[1-3]
    for i in (1, 2, 3):
        r = set_authentication_work(i, i)
        results.append(r)

    # exhibition[1] → creation_work[1,2] + artisan[1,2]
    r = set_exhibition_relations(1, [1, 2], [1, 2])
    results.append(r)

    # training_plan[1] → workshop[1] + artisan[1]
    r = set_training_plan_relations(1, 1, 1)
    results.append(r)

    # field_survey[1] → craft_category[1]
    r = set_field_survey_category(1, 1)
    results.append(r)

    # digitization[1] → skill_card[1]
    r = set_digitization_skill(1, 1)
    results.append(r)

    # ip_right[1] → creation_work[1] + skill_card[1]
    r = set_ip_right_relations(1, 1, 1)
    results.append(r)

    # evaluation[1] → artisan[1] + craft_category[1]
    r = set_evaluation_relations(1, 1, 1)
    results.append(r)

    # emer_rescue[1] → craft_category[1]
    r = set_emer_rescue_category(1, 1)
    results.append(r)

    ok_count = sum(1 for r in results if r["ok"])
    return {"ok": True, "total": len(results), "success": ok_count, "details": results}