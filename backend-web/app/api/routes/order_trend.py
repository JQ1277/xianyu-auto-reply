"""订单趋势和营收明细接口，在断开时取消数据库查询。"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.services.order_trend_service import OrderTrendService
from common.db.error_messages import get_public_database_error_message
from common.db.query_limits import is_select_timeout_error
from common.models.user import User
from common.schemas.common import ApiResponse
from common.utils.async_cleanup import complete_before_cancellation
from common.utils.auth_scope import resolve_owner_scope
from common.utils.request_disconnect import run_until_disconnected

router = APIRouter(tags=["cookies"])


async def get_trend_owner_id(
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> int | None:
    """管理员统计全局，普通用户统计本人，确定范围后归还鉴权连接。"""
    owner_id, _ = resolve_owner_scope(current_user)
    await complete_before_cancellation(session.close(), operation="归还订单趋势鉴权连接")
    return owner_id


@router.get(
    "/stats/order-trend", response_model=ApiResponse,
    operation_id="get_order_amount_trend_api_v1_cookies_stats_order_trend_get",
)
async def get_order_amount_trend(
    request: Request, owner_id: int | None = Depends(get_trend_owner_id),
) -> ApiResponse:
    """获取最近三十天的金额趋势，失败与超时返回明确的业务错误。"""
    async def load() -> dict:
        return {"trend": await OrderTrendService().get_trend(owner_id=owner_id, days=30)}

    return await _load_order_trend_response(request, owner_id, "订单趋势", "获取订单金额趋势成功", load)


@router.get("/stats/order-trend/orders", response_model=ApiResponse)
async def get_order_trend_details(
    request: Request,
    order_date: date,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    owner_id: int | None = Depends(get_trend_owner_id),
) -> ApiResponse:
    """获取某日纳入订单金额趋势的订单。"""
    return await _load_order_trend_response(
        request, owner_id, "营收订单", "获取营收订单成功",
        lambda: OrderTrendService().get_details(
            owner_id=owner_id, order_date=order_date, page=page, page_size=page_size,
        ),
    )


async def _load_order_trend_response(
    request: Request, owner_id: int | None, label: str, success_message: str,
    load: Callable[[], Awaitable[dict]],
) -> ApiResponse:
    try:
        data = await run_until_disconnected(request, load)
        if data is None:
            return ApiResponse(success=False, code=499, message=f"{label}请求已断开")
        return ApiResponse(success=True, message=success_message, data=data)
    except TimeoutError:
        return ApiResponse(success=False, code=504, message=f"{label}查询超时，请稍后刷新")
    except SQLAlchemyError as exc:
        if is_select_timeout_error(exc):
            return ApiResponse(success=False, code=504, message=f"{label}查询超时，请稍后刷新")
        return ApiResponse(
            success=False, code=503,
            message=get_public_database_error_message(exc) or f"{label}数据库查询失败，请稍后刷新",
        )
    except Exception:
        logger.exception("{}接口查询失败，owner_id={}", label, owner_id)
        return ApiResponse(success=False, code=500, message=f"{label}查询失败，请稍后刷新")
