"""One-time maintenance command: compress existing inventory images and create thumbnails.
Run from the project root after deploying 2.12.24 with database/storage credentials set.
"""
from io import BytesIO
from werkzeug.datastructures import FileStorage
import app as officeflow


def main():
    with officeflow.db_session() as db:
        rows = db.execute(
            "SELECT id, image_path, image_name, image_type FROM inventory_items "
            "WHERE active=1 AND image_path<>'' ORDER BY id"
        ).fetchall()
    converted = 0
    failed = 0
    for row in rows:
        item_id, old_path = int(row["id"]), row["image_path"]
        try:
            original = officeflow.storage_download(old_path)
            filename = row["image_name"] or ("inventory-item.jpg")
            upload = FileStorage(stream=BytesIO(original), filename=filename)
            new_path, new_name, new_type = officeflow.store_inventory_item_image(upload, item_id)
            with officeflow.db_session() as db:
                db.execute(
                    "UPDATE inventory_items SET image_path=?, image_name=?, image_type=?, updated_at=? WHERE id=?",
                    (new_path, new_name, new_type, officeflow.now_text(), item_id),
                )
            officeflow.delete_inventory_item_images(old_path)
            converted += 1
            print(f"Optimized item #{item_id}")
        except Exception as exc:
            failed += 1
            print(f"FAILED item #{item_id}: {exc}")
    print(f"Finished. Optimized: {converted}; failed: {failed}; total: {len(rows)}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
