"""Apply the card recorded on a successful publish log."""
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.db.session import async_session_maker
from common.models.publish_log import PublishLog
from common.services.card_matcher import CardMatcher


def card_binding_fields(log: PublishLog) -> dict:
    return {
        "delivery_card_id": log.delivery_card_id,
        "card_bind_status": log.card_bind_status or "not_requested",
        "card_bind_error": log.card_bind_error,
    }


async def bind_logged_card(session: AsyncSession, log_id: int, user_id: int) -> dict | None:
    """Bind only the original item and card. A retry never calls the publisher."""
    log = await session.scalar(
        select(PublishLog)
        .where(PublishLog.id == log_id, PublishLog.user_id == user_id)
        .with_for_update()
    )
    if log is None:
        return None
    if log.status != "success" or log.delivery_card_id is None:
        raise ValueError("只有已发布且预绑了卡券的记录才能绑卡")

    if log.card_bind_status != "bound":
        try:
            async with session.begin_nested():
                await CardMatcher(session).bind_published_card(log)
        except ValueError as exc:
            log.card_bind_status = "failed"
            log.card_bind_error = str(exc)
        except Exception:
            logger.exception("发布日志 {} 的卡券关联写入失败", log_id)
            log.card_bind_status = "failed"
            log.card_bind_error = "写入卡券关联失败，可单独重试"
        else:
            log.card_bind_status = "bound"
            log.card_bind_error = None

    result = {"log_id": log.id, "item_id": log.item_id, **card_binding_fields(log)}
    await session.commit()
    return result


async def bind_card_after_publish(log_id: int, user_id: int, card_id: int) -> dict:
    """Keep publish success separate from a later binding or database failure."""
    try:
        async with async_session_maker() as session:
            result = await bind_logged_card(session, log_id, user_id)
            if result is not None:
                return result
    except Exception:
        logger.exception("已发布商品的卡券处理未完成，发布日志 {}", log_id)
    return {
        "delivery_card_id": card_id,
        "card_bind_status": "pending",
        "card_bind_error": "卡券关联结果未确认，可在发布日志单独重试",
    }
