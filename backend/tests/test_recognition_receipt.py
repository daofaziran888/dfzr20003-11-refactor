"""门类引用校验与认定归类回执的场景测试：覆盖受理、撤回、签发和重投。"""
from __future__ import annotations

import pytest

from app.services import pipeline
from app.store import Store, store


@pytest.fixture()
def fresh(monkeypatch):
    """每个用例一份干净的 store，避免回执和引用互相串味。"""
    clean = Store()
    monkeypatch.setattr("app.store.store", clean)
    for module in (
        "app.services.pipeline", "app.services.base", "app.services.craft_category",
        "app.services.artisan", "app.services.skill_card",
    ):
        monkeypatch.setattr(f"{module}.store", clean, raising=False)
    yield clean


def _category(store_, entry_id, status):
    row = store_.find("craft_category", entry_id)
    row["status"] = status
    row["pending"] = status != "已确认"
    return row


class TestCategoryReferenceResolution:
    """门类引用：编号和名称各自可查，成对写出，找不到沿用原拒绝。"""

    def test_artisan_by_id_keeps_pair(self, fresh):
        result = pipeline.set_artisan_craft_category(1, 2)
        assert result["ok"] is True
        artisan = fresh.find("artisan", 1)
        assert artisan["门类ID"] == 2
        assert artisan["所属门类"] == fresh.find("craft_category", 2)["门类名称"]
        assert artisan["门类编号"] == fresh.find("craft_category", 2)["登记编号"]

    def test_artisan_by_name_alone(self, fresh):
        row = fresh.find("craft_category", 2)
        result = pipeline.set_artisan_craft_category(1, None, row["门类名称"], None)
        assert result["ok"] is True
        assert fresh.find("artisan", 1)["门类ID"] == 2

    def test_artisan_by_number_alone(self, fresh):
        result = pipeline.set_artisan_craft_category(1, None, None, "CRAF-0002")
        assert result["ok"] is True
        assert fresh.find("artisan", 1)["门类ID"] == 2

    def test_skill_card_by_number_alone(self, fresh):
        result = pipeline.set_skill_card_category(1, None, None, "CRAF-0003")
        assert result["ok"] is True
        assert fresh.find("skill_card", 1)["门类ID"] == 3
        assert fresh.find("skill_card", 1)["所属门类"] == fresh.find("craft_category", 3)["门类名称"]

    def test_missing_number_still_rejected(self, fresh):
        result = pipeline.set_artisan_craft_category(1, None, None, "CRAF-9999")
        assert result["ok"] is False
        assert "不存在" in result["message"]
        result = pipeline.set_skill_card_category(1, None, None, "CRAF-9999")
        assert result["ok"] is False

    def test_same_name_different_category_not_substituted(self, fresh):
        first = fresh.find("craft_category", 1)
        second = fresh.find("craft_category", 2)
        second["门类名称"] = first["门类名称"]
        # 只给名称时同名多行无法唯一定位，不替调用方挑一行。
        result = pipeline.set_artisan_craft_category(3, None, first["门类名称"], None)
        assert result["ok"] is False
        assert "CRAF-0001" in result["message"] and "CRAF-0002" in result["message"]
        # 给出编号才能精确落到指定那一行。
        result = pipeline.set_artisan_craft_category(3, None, first["门类名称"], "CRAF-0002")
        assert result["ok"] is True
        assert fresh.find("artisan", 3)["门类ID"] == 2
        assert fresh.find("artisan", 3)["所属门类"] == first["门类名称"]


class TestRecognitionReceipt:
    """认定归类回执：受理固定门类，签发校验生效，重投返回原回执。"""

    def _accept(self, artisan_id, category_id, number):
        return pipeline.accept_recognition(
            artisan_id, acceptance_no=number, craft_category_id=category_id)

    def test_accept_freezes_pair(self, fresh):
        result = self._accept(1, 2, "R-1")
        assert result["ok"] is True
        receipt = result["receipt"]
        assert receipt["门类ID"] == 2
        assert receipt["门类编号"] == "CRAF-0002"
        assert receipt["门类名称"] == fresh.find("craft_category", 2)["门类名称"]
        assert receipt["签发"] is False

    def test_issue_requires_effective_category(self, fresh):
        self._accept(1, 2, "R-1")
        assert pipeline.issue_recognition(1, "R-1")["ok"] is False
        _category(fresh, 2, "已确认")
        result = pipeline.issue_recognition(1, "R-1")
        assert result["ok"] is True
        assert result["receipt"]["签发"] is True
        assert result["receipt"]["签发门类编号"] == "CRAF-0002"
        assert fresh.find("artisan", 1)["status"] == "已确认"

    def test_issued_receipt_retrievable_by_number(self, fresh):
        self._accept(1, 2, "R-1")
        _category(fresh, 2, "已确认")
        pipeline.issue_recognition(1, "R-1")
        _category(fresh, 2, "已撤回")
        found = pipeline.get_recognition_receipt("R-1")
        assert found["ok"] is True
        assert found["issued"] is True
        assert found["issued_category"]["门类编号"] == "CRAF-0002"

    def test_replay_after_issue_returns_original(self, fresh):
        self._accept(1, 2, "R-1")
        _category(fresh, 2, "已确认")
        first = pipeline.issue_recognition(1, "R-1")
        assert first["ok"] is True and first["replayed"] is False
        again = pipeline.accept_recognition(1, acceptance_no="R-1", craft_category_id=2)
        assert again["ok"] is True
        assert again["replayed"] is True
        assert again["receipt"] is first["receipt"]
        assert again["receipt"]["签发"] is True
        # 受理号唯一，不会多出一张新回执。
        assert pipeline.list_recognition_receipts()["total"] == 1

    def test_receipt_bound_to_its_archive(self, fresh):
        self._accept(1, 2, "R-1")
        _category(fresh, 2, "已确认")
        other = pipeline.accept_recognition(2, acceptance_no="R-1", craft_category_id=2)
        assert other["ok"] is False
        assert pipeline.issue_recognition(2, "R-1")["ok"] is False

    def test_withdraw_between_accept_and_issue_blocks_issue(self, fresh):
        self._accept(1, 2, "R-1")
        _category(fresh, 2, "已撤回")
        result = pipeline.issue_recognition(1, "R-1")
        assert result["ok"] is False
        assert fresh.find("artisan", 1)["status"] != "已确认"

    def test_renamed_category_same_number_still_issues(self, fresh):
        self._accept(1, 2, "R-1")
        _category(fresh, 2, "已确认")
        fresh.find("craft_category", 2)["门类名称"] = "改名后的门类"
        result = pipeline.issue_recognition(1, "R-1")
        assert result["ok"] is True
        assert result["receipt"]["签发门类编号"] == "CRAF-0002"
        assert fresh.find("artisan", 1)["所属门类"] == "改名后的门类"

    def test_new_acceptance_after_withdrawal_cannot_be_issued(self, fresh):
        _category(fresh, 2, "已撤回")
        accepted = self._accept(2, 2, "R-2")
        assert accepted["ok"] is True
        assert pipeline.issue_recognition(2, "R-2")["ok"] is False


class TestServiceActionIntegration:
    """档案动作走回执：点认定时按受理号办理资格确认。"""

    def _service(self):
        from app.services import service_for
        return service_for("artisan")

    def test_accept_then_issue_via_actions(self, fresh):
        service = self._service()
        _category(fresh, 2, "已确认")
        entry, message = service.run_action(
            1, "受理认定", {"values": {"受理号": "R-1", "门类编号": "CRAF-0002"}})
        assert entry is not None
        assert entry["受理号"] == "R-1"
        entry, _ = service.run_action(
            1, "认定传承人", {"values": {"受理号": "R-1"}})
        assert entry["status"] == "已确认"
        receipt = pipeline.get_recognition_receipt("R-1")["receipt"]
        assert receipt["签发"] is True

    def test_plain_official_action_still_works(self, fresh):
        service = self._service()
        entry, _ = service.run_action(1, "认定传承人", {"values": {}})
        assert entry["status"] == "已确认"
