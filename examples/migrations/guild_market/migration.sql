-- Sales move to their own table, the ban flag becomes a status, and two names change.
CREATE TABLE sale (
  listing_id integer PRIMARY KEY REFERENCES listing,
  buyer_id uuid NOT NULL REFERENCES player,
  sold_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO sale (listing_id, buyer_id) SELECT listing_id, sold_to FROM listing WHERE sold_to IS NOT NULL;
ALTER TABLE listing DROP COLUMN sold_to;
ALTER TABLE player RENAME COLUMN handle TO display_name;
ALTER TABLE player ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','banned'));
UPDATE player SET status = 'banned' WHERE banned;
ALTER TABLE player DROP COLUMN banned;
ALTER FUNCTION guild_wealth(integer) RENAME TO guild_gold;
