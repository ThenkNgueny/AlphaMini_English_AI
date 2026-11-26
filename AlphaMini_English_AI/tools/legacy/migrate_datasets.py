#!/usr/bin/env python3
"""
Migrate datasets from s-<hash> names to human-readable names.

Safe approach:
1. For each migration: read old dataset
2. Verify page count matches expected
3. Update dataset_id
4. Rename folder to new name
5. Verify new dataset is readable
6. (optional) remove old folder if rename succeeded

Mapping (confirmed via SHA verification):
  s-0d20233d... → Tieng-anh-3-Global-Success-Tap-1   (80 pages)
  s-16c56ba9... → Tieng-Anh-1-Global-Success-fix     (23 pages, partial)
  s-363b9c04... → Tieng-anh-4-Global-Success-Tap-1   (8 pages, partial)
  tieng-anh-4-global-success-tap-2 → Tieng-anh-4-Global-Success-Tap-2  (78 pages)

SKIP (no valid PDF):
  s-41078d... → temp .md file
  s-add984a9... → 423-byte non-PDF file
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "data" / "datasets"

# old_name → (new_name, expected_pages)
# NOTE: s-<hash> folder names use FIRST 8 HEX CHARS (not full 32-char SHA)
MIGRATIONS = [
    ("tieng-anh-3-global-success-tap-1", "Tieng-anh-3-Global-Success-Tap-1", 80),
    ("s-16c56ba97", "Tieng-Anh-1-Global-Success-fix", 23),
    ("s-363b9c04", "Tieng-anh-4-Global-Success-Tap-1", 8),
    ("tieng-anh-4-global-success-tap-2", "Tieng-anh-4-Global-Success-Tap-2", 78),
]


def load_dataset(path):
    """Load dataset.json and return (obj, pages_count)."""
    ds_file = path / "dataset.json"
    with open(ds_file, encoding="utf-8") as f:
        obj = json.load(f)
    # Pages are in content.pages
    pages = obj.get("content", {}).get("pages", [])
    return obj, len(pages)


def save_dataset(path, obj):
    """Save dataset.json."""
    ds_file = path / "dataset.json"
    with open(ds_file, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def migrate_one(old_name, new_name, expected_pages):
    """Migrate one dataset."""
    old_path = DATASETS / old_name
    new_path = DATASETS / new_name

    print(f"\n{'='*60}")
    print(f"MIGRATING: {old_name}")
    print(f"  → {new_name}")

    # Check old path exists
    if not old_path.exists():
        print(f"  [SKIP] Old path does not exist: {old_path}")
        return True

    # Check new path doesn't already exist
    if new_path.exists():
        print(f"  [SKIP] New path already exists: {new_path}")
        return True

    # Load and verify
    try:
        obj, page_count = load_dataset(old_path)
    except Exception as e:
        print(f"  [ERROR] Cannot load dataset: {e}")
        return False

    print(f"  Loaded: {page_count} pages")

    # Verify page count
    if expected_pages and page_count != expected_pages:
        print(f"  [WARN] Page count mismatch: expected {expected_pages}, got {page_count}")

    # Check source
    source = obj.get("source", {})
    src_file = source.get("filename", "unknown")
    src_sha = source.get("sha256", "")
    print(f"  Source: {src_file} (SHA: {src_sha[:16] if src_sha else 'N/A'}...)")

    # Update dataset_id
    old_dataset_id = obj.get("dataset_id", "")
    if old_dataset_id == new_name:
        print(f"  [SKIP] Already migrated (dataset_id={new_name})")
        return True

    obj["dataset_id"] = new_name
    print(f"  Updated dataset_id: {old_dataset_id!r} → {new_name!r}")

    # Save updated dataset.json to old location first
    save_dataset(old_path, obj)
    print(f"  Saved updated dataset.json")

    # Now rename folder
    try:
        # On Windows, if new_path already exists (shouldn't), this will fail
        old_path.rename(new_path)
        print(f"  Renamed: {old_path.name} → {new_path.name}")
    except Exception as e:
        print(f"  [ERROR] Rename failed: {e}")
        return False

    # Verify new dataset is readable
    try:
        obj2, pages2 = load_dataset(new_path)
        assert pages2 == page_count, f"Page count changed: {pages2} vs {page_count}"
        assert obj2.get("dataset_id") == new_name, f"dataset_id wrong: {obj2.get('dataset_id')}"
        print(f"  [OK] Verified: {pages2} pages, dataset_id={new_name!r}")
    except Exception as e:
        print(f"  [ERROR] Verification failed: {e}")
        # Try to restore
        try:
            new_path.rename(old_path)
            print(f"  Restored original folder")
        except:
            pass
        return False

    return True


def main():
    print("DATASET MIGRATION: s-<hash> → human-readable names")
    print("=" * 60)

    # First pass: verify all old datasets exist and are readable
    print("\n[PASS 1] Verifying all old datasets...")
    for old_name, new_name, expected_pages in MIGRATIONS:
        p = DATASETS / old_name
        if p.exists():
            try:
                obj, n = load_dataset(p)
                src = obj.get("source", {}).get("filename", "unknown")
                print(f"  OK: {old_name} ({n} pages) → {new_name} [{src}]")
            except Exception as e:
                print(f"  ERROR: {old_name}: {e}")
        else:
            print(f"  MISSING: {old_name} (already migrated or missing)")

    # Second pass: migrate
    print("\n[PASS 2] Migrating datasets...")
    results = []
    for old_name, new_name, expected_pages in MIGRATIONS:
        ok = migrate_one(old_name, new_name, expected_pages)
        results.append((old_name, new_name, ok))

    # Summary
    print(f"\n{'='*60}")
    print("MIGRATION SUMMARY")
    print("=" * 60)
    for old_name, new_name, ok in results:
        status = "OK" if ok else "FAIL"
        print(f"  [{status}] {old_name} → {new_name}")

    # List final structure
    print(f"\nFINAL DATASETS STRUCTURE:")
    for d in sorted(DATASETS.iterdir()):
        if d.is_dir() and d.name != ".gitkeep":
            try:
                obj, n = load_dataset(d)
                src = obj.get("source", {}).get("filename", "unknown")
                print(f"  {d.name}/ ({n} pages) [{src}]")
            except Exception as e:
                print(f"  {d.name}/ (ERROR: {e})")

    all_ok = all(r[2] for r in results)
    print(f"\nOverall: {'ALL OK' if all_ok else 'SOME FAILED'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
