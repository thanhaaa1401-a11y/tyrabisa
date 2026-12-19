import datetime
import json
from unittest.mock import patch

import tracker


def test_prune_history_keeps_only_current_month(tmp_path):
    hist_file = tmp_path / "post_history.json"
    nov_ts = datetime.datetime(2026, 11, 29, 21, 0, 0, tzinfo=tracker.VN_TZ).timestamp()
    dec_ts = datetime.datetime(2026, 12, 10, 21, 0, 0, tzinfo=tracker.VN_TZ).timestamp()

    seed = [
        {"url": "https://fb.com/1", "nick_id": "nick1", "posted_at_ts": dec_ts, "created_at": "21:00:00 10/12/2026"},
        {"url": "https://fb.com/2", "nick_id": "nick2", "posted_at_ts": nov_ts, "created_at": "21:00:00 29/11/2026"},
        {"url": "https://fb.com/3", "nick_id": "nick3", "created_at": "10:00:00 24/11/2026"},
        {"url": "https://fb.com/4", "nick_id": "nick1", "created_at": "08:00:00 01/12/2026"},
    ]
    hist_file.write_text(json.dumps(seed), encoding="utf-8")

    dec_now = datetime.datetime(2026, 12, 11, 1, 30, 0, tzinfo=tracker.VN_TZ)
    with patch.object(tracker, "POST_HISTORY_FILE", str(hist_file)):
        kept_dec = tracker.load_pruned_post_history(now_dt=dec_now)
        assert [x["url"] for x in kept_dec] == ["https://fb.com/1", "https://fb.com/4"]
        persisted = json.loads(hist_file.read_text(encoding="utf-8"))
        assert [x["url"] for x in persisted] == ["https://fb.com/1", "https://fb.com/4"]

        # When the month rolls over to 01/2027, previous month's entries are wiped completely
        jan_now = datetime.datetime(2027, 1, 1, 0, 5, 0, tzinfo=tracker.VN_TZ)
        kept_jan = tracker.load_pruned_post_history(now_dt=jan_now)
        assert kept_jan == []
        assert json.loads(hist_file.read_text(encoding="utf-8")) == []


def test_save_single_post_prunes_stale_months(tmp_path):
    hist_file = tmp_path / "post_history.json"
    nov_ts = datetime.datetime(2026, 11, 19, 10, 0, 0, tzinfo=tracker.VN_TZ).timestamp()
    dec_ts = datetime.datetime(2026, 12, 11, 1, 35, 0, tzinfo=tracker.VN_TZ).timestamp()
    hist_file.write_text(
        json.dumps([{"url": "https://fb.com/old", "posted_at_ts": nov_ts}]),
        encoding="utf-8",
    )

    dec_now = datetime.datetime(2026, 12, 11, 1, 35, 0, tzinfo=tracker.VN_TZ)
    with patch.object(tracker, "POST_HISTORY_FILE", str(hist_file)), \
         patch.object(tracker, "_get_vn_now", return_value=dec_now):
        tracker.save_single_post_to_history({
            "url": "https://fb.com/new",
            "nick_id": "nick1",
            "posted_at_ts": dec_ts,
            "created_at": "01:35:00 11/12/2026",
        })
        saved = json.loads(hist_file.read_text(encoding="utf-8"))
        assert [x["url"] for x in saved] == ["https://fb.com/new"]
