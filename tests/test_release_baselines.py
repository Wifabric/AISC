"""Published Windows release selection for migration acceptance."""
from pathlib import Path
import runpy

import pytest


def release(version, digest="a", draft=False):
    return dict(tag_name="v" + version, draft=draft, assets=[dict(
        name=f"AISC-Workbench-{version}-setup.exe", digest="sha256:" + digest * 64)])


def select(target, pages):
    api = runpy.run_path(str(Path("scripts/acceptance/release_baselines.py")))
    return api["select"](target, api["catalog"](pages))


def test_previous_and_higher_use_numeric_order_across_pages():
    refs = select("2.2.3-preview.11", [
        [release("2.2.3-preview.12", "b"), release("2.2.3-preview.9"), release("2.3.0", "c")],
        [release("2.2.3-preview.10", "d"), release("2.2.3-preview.11"), release("2.2.4", draft=True)]])
    assert refs == ("2.2.3-preview.10", "2.2.3-preview.12")

@pytest.mark.parametrize("target,previous,higher", [
    ("2.2.3-internal.543", None, "2.2.3-preview.1"),
    ("2.2.3-preview.1", None, "2.2.3-preview.10"),
    ("2.2.3-preview.2", "2.2.3-preview.1", "2.2.3-preview.10"),
    ("2.2.3", "2.2.3-preview.10", None),
    ("2.3.0", None, None),
])
def test_never_substitute_drafts_internals_or_unrelated_previews(target, previous, higher):
    assert select(target, [[release("2.2.2-preview.20"), release("2.2.3-internal.900"),
                            release("2.2.3-preview.1"), release("2.2.3-preview.10"),
                            release("2.2.3-preview.11", draft=True)]]) == (previous, higher)


@pytest.mark.parametrize("pages", [
    [], [[]], [[release("2.2.2-preview.9")]], [[release("2.2.3-preview.1", "z")]],
    [[release("2.2.3-preview.1"), release("2.2.3-preview.1")]],
    [[release("2.2.3-preview.1"), dict(release("2.2.3-preview.2"), assets=[])]],
])
def test_missing_or_unverifiable_latest_predecessor_blocks(pages):
    with pytest.raises(ValueError):
        select("2.2.3-preview.3", pages)


def test_preview_pair_binds_two_published_installers_and_rejects_fake_targets():
    api = runpy.run_path(str(Path("scripts/acceptance/release_baselines.py")))
    low, high = "2.2.3-preview.2", "2.2.3-preview.10"
    catalog = api["catalog"]([[release(low), release(high, "b"), release("2.2.3", draft=True)]])
    pair = api["preview_pair"]
    assert pair(low, high, catalog) == {low: "a"*64, high: "b"*64}
    with pytest.raises(api["PairUnavailable"]):
        pair(low, "2.2.3", catalog)
    for lower, higher, inventory in [
        (high, low, catalog), (low, low, catalog), (low, "2.2.3", catalog),
        (low, high, {low: None, high: "b"*64}), (low, high, {low: "a"*64, high: "a"*64}),
        (low, high, {low: "a"*64, high: "invalid"}), ("2.2.3-internal.7", high, catalog),
        ("https://example.invalid/setup.exe", high, catalog),
        (low, "../bad", catalog), (low, high + "; echo 1", catalog),
    ]:
        with pytest.raises(ValueError):
            pair(lower, higher, inventory)
