"""Unit tests verifying run_matrix_cron_loop immediately refreshes when Matrix config changes."""
import threading
import time
from unittest.mock import patch

import matrix_manager
import server


def test_cron_loop_refreshes_immediately_on_save_matrix():
    """Deleting/changing slots while cron is sleeping must update tracker immediately."""
    state_sequence = {
        "slot": {
            "id": "slot_old",
            "label": "Khung 5 (06:09)",
            "time": "23:58",
            "enabled": True,
        }
    }

    def fake_calc():
        return {"next_slot": state_sequence["slot"]}

    tracker_updates = []

    def fake_update_tracker(**kwargs):
        tracker_updates.append(kwargs)

    server.SCHEDULE_STOPPED.clear()
    server.MATRIX_CONFIG_CHANGED.clear()

    with patch.object(matrix_manager, "calculate_next_matrix_slot", side_effect=fake_calc), \
         patch.object(matrix_manager, "save_matrix_config"), \
         patch.object(server, "update_tracker", side_effect=fake_update_tracker), \
         patch.object(server, "add_tracker_log"):

        t = threading.Thread(target=server.run_matrix_cron_loop, daemon=True)
        t.start()

        # Wait for initial Khung 5 wait status
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any("Khung 5 (06:09)" in str(u.get("status_text", "")) for u in tracker_updates):
                break
            time.sleep(0.02)
        assert any("Khung 5 (06:09)" in str(u.get("status_text", "")) for u in tracker_updates)

        # Simulate user deleting Khung 5 and keeping only Khung 6 (09:25)
        state_sequence["slot"] = {
            "id": "slot_new",
            "label": "Khung 6 (09:25)",
            "time": "23:59",
            "enabled": True,
        }
        server.save_matrix_endpoint(server.SaveMatrixPayload(config={"slots": [state_sequence["slot"]]}))

        # Must refresh tracker immediately (< 1s), without waiting hours for 23:58!
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any("Khung 6 (09:25)" in str(u.get("status_text", "")) for u in tracker_updates):
                break
            time.sleep(0.02)
        assert any("Khung 6 (09:25)" in str(u.get("status_text", "")) for u in tracker_updates)

        # Simulate disabling all slots -> paused waiting state
        state_sequence["slot"] = None
        server.save_matrix_endpoint(server.SaveMatrixPayload(config={"slots": []}))
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any("Chờ bật khung giờ" in str(u.get("status_text", "")) for u in tracker_updates):
                break
            time.sleep(0.02)
        assert any("Chờ bật khung giờ" in str(u.get("status_text", "")) for u in tracker_updates)

        # Stop cleanly
        server.stop_campaign_internal()
        t.join(timeout=2.0)
        assert not t.is_alive()


def test_build_slot_interleaved_plan_runs_with_random_shuffle():
    """Calling build_slot_interleaved_plan must import random and build a valid interleaved plan."""
    fake_slot = {
        "id": "slot_test",
        "rotations": [
            {"district": "Quận 1", "nick_id": "nick1", "template_name": "T1", "max_groups": 3},
            {"district": "Quận 3", "nick_id": "nick2", "template_name": "T2", "max_groups": 3},
        ],
    }
    fake_groups = [
        {"name": "Cho thuê Quận 1 A", "url": "https://fb.com/g/1", "members_count": 100},
        {"name": "Cho thuê Quận 1 B", "url": "https://fb.com/g/2", "members_count": 90},
        {"name": "Cho thuê Quận 3 A", "url": "https://fb.com/g/3", "members_count": 120},
        {"name": "Cho thuê Quận 3 B", "url": "https://fb.com/g/4", "members_count": 80},
    ]
    with patch.object(matrix_manager, "get_slot_by_id", return_value=fake_slot), \
         patch.object(matrix_manager, "load_groups_cache", return_value=fake_groups), \
         patch.object(matrix_manager, "is_group_in_district", side_effect=lambda name, dist: dist in name):
        plan = matrix_manager.build_slot_interleaved_plan("slot_test")
        assert len(plan) == 4
        assert {p["group_url"] for p in plan} == {"https://fb.com/g/1", "https://fb.com/g/2", "https://fb.com/g/3", "https://fb.com/g/4"}
