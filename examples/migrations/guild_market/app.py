from uuid import UUID

import psycopg

HERO = UUID('d3d078bf-2fc1-425e-6d44-10ccb6ed6df9')


def find_player(conn: psycopg.Connection, handle: str = 'hero_12'):
    return conn.execute(
        "SELECT player_id, gold FROM player WHERE handle = %s",
        (handle,),
    )


def open_listings(conn: psycopg.Connection, item_id: int = 9):
    return conn.execute(
        "SELECT listing_id, price FROM listing WHERE item_id = %s AND sold_to IS NULL ORDER BY price",
        (item_id,),
    )


def richest_guilds(conn: psycopg.Connection):
    return conn.execute(
        "SELECT name, guild_wealth(guild_id) AS wealth FROM guild ORDER BY wealth DESC",
    )


def give_gold(conn: psycopg.Connection, amount: int = 50, player_id: UUID = HERO):
    return conn.execute(
        "UPDATE player SET gold = gold + %s WHERE player_id = %s",
        (amount, player_id,),
    )


def ban(conn: psycopg.Connection, player_id: UUID = HERO):
    return conn.execute(
        "UPDATE player SET banned = true WHERE player_id = %s",
        (player_id,),
    )


def offer(conn: psycopg.Connection, seller: UUID = HERO, item_id: int = 9, price: int = 400):
    return conn.execute(
        "INSERT INTO listing (seller_id, item_id, price) VALUES (%s, %s, %s)",
        (seller, item_id, price,),
    )


def rare_items(conn: psycopg.Connection, rarity: int = 4):
    return conn.execute(
        "SELECT name, stats->>'power' AS power FROM item WHERE rarity >= %s",
        (rarity,),
    )


def guild_sizes(conn: psycopg.Connection):
    return conn.execute(
        "SELECT g.name, count(p.player_id) FROM guild g LEFT JOIN player p USING (guild_id) GROUP BY g.name",
    )


def buy(conn: psycopg.Connection, buyer: UUID = HERO, listing_id: int = 5):
    return conn.execute(
        "UPDATE listing SET sold_to = %s WHERE listing_id = %s AND sold_to IS NULL",
        (buyer, listing_id,),
    )


def new_leader(conn: psycopg.Connection, leader: UUID = HERO, guild_id: int = 3):
    return conn.execute(
        "UPDATE guild SET leader_id = %s WHERE guild_id = %s",
        (leader, guild_id,),
    )
