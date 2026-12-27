-- Story: the player market inside a fantasy online game.
-- Stresses: UUIDs, money that must never go negative, deferred rules, a trigger, a function.
CREATE TABLE player (
  player_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  handle    varchar(24) NOT NULL UNIQUE,
  gold      bigint NOT NULL DEFAULT 0 CHECK (gold >= 0),
  banned    boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE guild (
  guild_id  serial PRIMARY KEY,
  name      text NOT NULL UNIQUE,
  leader_id uuid NOT NULL REFERENCES player DEFERRABLE INITIALLY DEFERRED
);
ALTER TABLE player ADD COLUMN guild_id integer REFERENCES guild;
CREATE TABLE item (
  item_id  serial PRIMARY KEY,
  name     text NOT NULL,
  rarity   smallint NOT NULL CHECK (rarity BETWEEN 1 AND 5),
  stats    json
);
CREATE TABLE listing (
  listing_id serial PRIMARY KEY,
  seller_id  uuid NOT NULL REFERENCES player,
  item_id    integer NOT NULL REFERENCES item,
  price      bigint NOT NULL CHECK (price > 0),
  sold_to    uuid REFERENCES player,
  CHECK (sold_to IS DISTINCT FROM seller_id)
);
CREATE FUNCTION touch_player() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TRIGGER player_touch BEFORE UPDATE ON player FOR EACH ROW EXECUTE FUNCTION touch_player();
CREATE FUNCTION guild_wealth(g integer) RETURNS bigint LANGUAGE sql STABLE AS
  'SELECT coalesce(sum(gold),0)::bigint FROM player WHERE guild_id = g';

INSERT INTO player (player_id, handle, gold, banned, updated_at)
SELECT md5('p'||g)::uuid, 'hero_' || g, (g*7919) % 100000, g % 41 = 0, timestamptz '2026-12-26' - g * interval '17 hours' FROM generate_series(1,500) g;
INSERT INTO guild (name, leader_id) SELECT 'Guild ' || g, md5('p'||g)::uuid FROM generate_series(1,6) g;
-- the trigger would replace the fixed dates with the load time
ALTER TABLE player DISABLE TRIGGER player_touch;
UPDATE player SET guild_id = 1 + (abs(hashtext(handle)) % 6) WHERE gold % 3 <> 0;
ALTER TABLE player ENABLE TRIGGER player_touch;
INSERT INTO item (name, rarity, stats)
SELECT 'Item ' || g, 1 + g % 5, json_build_object('power', g % 90) FROM generate_series(1,80) g;
INSERT INTO listing (seller_id, item_id, price, sold_to)
SELECT md5('p'||(1 + g % 500))::uuid, 1 + g % 80, 10 + g % 5000,
       CASE WHEN g % 4 = 0 THEN md5('p'||(1 + (g+7) % 500))::uuid END
FROM generate_series(1,1500) g;
