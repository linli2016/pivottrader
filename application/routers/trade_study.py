from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict, Any

from application.services.trade_study_service import (
    trade_study_service,
    SETUP_CATEGORIES,
)

router = APIRouter(prefix="/api/trade-study", tags=["trade-study"])


class TradeStudyCreateSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    symbol: str
    traded_symbol: Optional[str] = None
    trader: str = "Martin Luk"
    setup_type: str = "BO"
    direction: Optional[str] = None
    entry_date: str
    entry_time: Optional[str] = ""
    entry_price: Optional[float] = None
    stop_price: Optional[float] = None
    exit_date: Optional[str] = None
    exit_price: Optional[float] = None
    status: Optional[str] = None
    study_status: Optional[str] = "UNSEEN"
    saved: bool = False
    video_url: Optional[str] = None
    video_timestamp: Optional[str] = ""
    notes: Optional[str] = ""
    initial_quote: Optional[str] = ""
    executions: Optional[List[Dict[str, Any]]] = None
    timeline: Optional[List[Dict[str, Any]]] = None


class TradeStudyUpdateSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    symbol: Optional[str] = None
    traded_symbol: Optional[str] = None
    trader: Optional[str] = None
    setup_type: Optional[str] = None
    direction: Optional[str] = None
    entry_date: Optional[str] = None
    entry_time: Optional[str] = None
    entry_price: Optional[float] = None
    stop_price: Optional[float] = None
    exit_date: Optional[str] = None
    exit_price: Optional[float] = None
    status: Optional[str] = None
    study_status: Optional[str] = None
    saved: Optional[bool] = None
    video_url: Optional[str] = None
    video_timestamp: Optional[str] = None
    notes: Optional[str] = None
    executions: Optional[List[Dict[str, Any]]] = None
    timeline: Optional[List[Dict[str, Any]]] = None


class TimelineNoteCreateSchema(BaseModel):
    date: Optional[str] = None
    timestamp: str = "00:00"
    ticker: Optional[str] = None
    text: str
    video_url: Optional[str] = None


class AlpacaConfigSchema(BaseModel):
    api_key: str
    api_secret: str


@router.get("/meta")
async def get_trade_study_meta():
    return {
        "setup_categories": SETUP_CATEGORIES,
        "alpaca": trade_study_service.get_alpaca_status(),
    }


@router.get("/alpaca-config")
async def get_alpaca_config():
    return trade_study_service.get_alpaca_status()


@router.post("/alpaca-config")
async def save_alpaca_config(payload: AlpacaConfigSchema):
    if not payload.api_key.strip() or not payload.api_secret.strip():
        raise HTTPException(status_code=400, detail="Both API Key and API Secret are required")
    return trade_study_service.save_alpaca_credentials(payload.api_key, payload.api_secret)


@router.get("/trades")
async def list_study_trades():
    return trade_study_service.list_trades()


@router.get("/trades/{trade_id}")
async def get_study_trade(trade_id: str):
    trade = trade_study_service.get_trade(trade_id)
    if not trade:
        raise HTTPException(status_code=404, detail="Trade study not found")
    return trade


@router.post("/trades")
async def create_study_trade(payload: TradeStudyCreateSchema):
    try:
        return trade_study_service.create_trade(payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/trades/{trade_id}")
async def update_study_trade(trade_id: str, payload: TradeStudyUpdateSchema):
    updated = trade_study_service.update_trade(trade_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Trade study not found")
    return updated


@router.delete("/trades/{trade_id}")
async def delete_study_trade(trade_id: str):
    deleted = trade_study_service.delete_trade(trade_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Trade study not found")
    return {"status": "deleted", "id": trade_id}


@router.post("/trades/{trade_id}/timeline")
async def add_timeline_note(trade_id: str, payload: TimelineNoteCreateSchema):
    try:
        updated = trade_study_service.add_timeline_note(trade_id, payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="Trade study not found")
    return updated


@router.delete("/trades/{trade_id}/timeline/{note_id}")
async def delete_timeline_note(trade_id: str, note_id: str):
    updated = trade_study_service.delete_timeline_note(trade_id, note_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Trade study not found")
    return updated


@router.get("/bars")
async def get_study_bars(
    symbol: str = Query(..., description="Ticker symbol"),
    timeframe: str = Query("daily", description="daily | 30m | 5m"),
    entry_date: Optional[str] = Query(None, description="YYYY-MM-DD anchor date"),
    force_refresh: bool = Query(False, description="Bypass local intraday cache"),
):
    tf = timeframe.strip().lower()
    if tf == "daily":
        return trade_study_service.get_daily_bars(symbol=symbol, entry_date=entry_date)
    if tf in ("5m", "30m"):
        if not entry_date:
            raise HTTPException(status_code=400, detail="entry_date is required for intraday bars")
        try:
            return trade_study_service.get_intraday_bars(
                symbol=symbol,
                entry_date=entry_date,
                timeframe=tf,
                force_refresh=force_refresh,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    raise HTTPException(status_code=400, detail="timeframe must be 'daily', '30m', or '5m'")
