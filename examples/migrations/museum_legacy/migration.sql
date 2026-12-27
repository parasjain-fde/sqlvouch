-- The main table gets plain lower-case names, and values become plain numbers.
ALTER TABLE "Artefact" RENAME TO artefact;
ALTER TABLE artefact RENAME COLUMN "ArtefactNo" TO artefact_no;
ALTER TABLE artefact RENAME COLUMN "Title" TO title;
ALTER TABLE artefact RENAME COLUMN "Year Found" TO year_found;
ALTER TABLE artefact RENAME COLUMN "order" TO shelf_order;
ALTER TABLE artefact RENAME COLUMN "GalleryRef" TO gallery_ref;
ALTER TABLE artefact RENAME COLUMN "Value_INR" TO value_inr;
ALTER TABLE artefact ALTER COLUMN value_inr TYPE numeric(14,2) USING value_inr::numeric;
ALTER TABLE movement_log RENAME COLUMN "ArtefactNo" TO artefact_no;
