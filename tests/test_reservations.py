"""Isolated tests for road block creation, reservation, conflict prevention, and release."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.block_manager import BlockConflictError, BlockError, BlockManager, BlockNotFoundError
from backend.database import DatabaseManager


@pytest.fixture()
def manager(tmp_path: Path) -> BlockManager:
    db = DatabaseManager(db_path=tmp_path / "blocks_test.db")
    return BlockManager(db=db)


def test_create_and_list_block(manager: BlockManager):
    blk = manager.create_block(
        block_id="BLK-01",
        name="Hairpin Bend North",
        start_lat=11.6640,
        start_lon=78.1455,
        end_lat=11.6644,
        end_lon=78.1458,
    )
    assert blk["block_id"] == "BLK-01"
    assert blk["length_m"] == 50.0
    assert blk["status"] == "FREE"
    assert len(manager.list_blocks()) == 1


def test_reject_zero_or_invalid_coordinates(manager: BlockManager):
    with pytest.raises(BlockError):
        manager.create_block("BLK-BAD", "Zero", 0.0, 0.0, 11.66, 78.14)
    with pytest.raises(BlockError):
        manager.create_block("BLK-OOB", "OutOfBounds", 95.0, 78.14, 11.66, 78.14)


def test_reservation_conflict_prevention(manager: BlockManager):
    manager.create_block("BLK-02", "Fog Zone A", 11.6650, 78.1460, 11.6654, 78.1463)

    reserved = manager.reserve_block("BLK-02", "TRUCK_A")
    assert reserved["status"] == "RESERVED"
    assert reserved["reserved_by"] == "TRUCK_A"
    assert reserved["reserved_at"] is not None

    # Second truck cannot reserve the same block simultaneously
    with pytest.raises(BlockConflictError):
        manager.reserve_block("BLK-02", "TRUCK_B")

    # Different truck cannot occupy a block reserved by TRUCK_A
    with pytest.raises(BlockConflictError):
        manager.occupy_block("BLK-02", "TRUCK_B")

    # TRUCK_A can occupy its own reserved block
    occupied = manager.occupy_block("BLK-02", "TRUCK_A")
    assert occupied["status"] == "OCCUPIED"
    assert occupied["occupied_by"] == "TRUCK_A"

    # TRUCK_B cannot release TRUCK_A's block without force
    with pytest.raises(BlockConflictError):
        manager.release_block("BLK-02", truck_id="TRUCK_B")

    # TRUCK_A releases -> FREE again
    released = manager.release_block("BLK-02", truck_id="TRUCK_A")
    assert released["status"] == "FREE"
    assert released["reserved_by"] is None
    assert released["occupied_by"] is None


def test_admin_status_and_delete(manager: BlockManager):
    manager.create_block("BLK-03", "Bridge Entry", 11.6660, 78.1470, 11.6664, 78.1473)
    warn = manager.set_block_status("BLK-03", "WARNING", notes="Dense fog reported")
    assert warn["status"] == "WARNING"
    assert warn["notes"] == "Dense fog reported"

    # Cannot reserve a WARNING or BLOCKED segment
    with pytest.raises(BlockConflictError):
        manager.reserve_block("BLK-03", "TRUCK_A")

    manager.delete_block("BLK-03")
    with pytest.raises(BlockNotFoundError):
        manager.get_block("BLK-03")
