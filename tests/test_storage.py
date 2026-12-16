import pytest
from app.repositories.storage import StorageRepository


@pytest.mark.asyncio
async def test_quota_enforcement_and_admin_bypass(tmp_path):
    repo = StorageRepository(db_path=str(tmp_path / "test.db"))
    repo.admin_id = 999
    repo.daily_limit = 2
    await repo.init_db()

    # Regular user allowed twice, blocked on 3rd
    assert await repo.check_and_increment_quota(101) == (True, 1)
    assert await repo.check_and_increment_quota(101) == (True, 0)
    assert await repo.check_and_increment_quota(101) == (False, 0)

    # Admin user bypasses limit
    assert await repo.check_and_increment_quota(999) == (True, 9999)


@pytest.mark.asyncio
async def test_save_and_retrieve_user_doc(tmp_path):
    repo = StorageRepository(db_path=str(tmp_path / "test.db"))
    await repo.init_db()

    await repo.save_user_doc(101, "attention_paper.pdf", "Full paper content here.")
    cached = await repo.get_user_doc(101)

    assert cached == ("attention_paper.pdf", "Full paper content here.")
    assert await repo.get_user_doc(202) is None
