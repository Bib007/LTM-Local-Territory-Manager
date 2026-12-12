ALTER TABLE c63_delivery ADD COLUMN handle_hash BLOB CHECK(length(handle_hash)=32);
ALTER TABLE c15_codes ADD COLUMN delivery_hash BLOB CHECK(length(delivery_hash) IN (0,32));
