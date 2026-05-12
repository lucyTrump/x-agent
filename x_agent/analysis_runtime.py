from typing import Any, Callable, Dict, List


def analyze_ingest_batch(
    metadata: Dict[str, Any],
    rows: List[Dict[str, str]],
    ingest_batch_id: int,
    *,
    build_analysis_input: Callable[[Dict[str, Any], List[Dict[str, str]]], Dict[str, Any]],
    analysis_user_prompt: Callable[[Dict[str, Any], Dict[str, Any]], str],
    call_analysis_model: Callable[[str, Dict[str, Any]], tuple[Dict[str, Any], str]],
    save_analysis_run: Callable[..., int],
    mark_tweets_analyzed: Callable[[List[str], int], int],
    push_analysis_to_telegram: Callable[..., Dict[str, str]],
    update_analysis_run_telegram_result: Callable[[int, str, str], None] = lambda _id, _status, _error: None,
) -> Dict[str, Any]:
    input_payload = build_analysis_input(metadata, rows)
    prompt_text = analysis_user_prompt(input_payload, metadata)
    try:
        report, raw_text = call_analysis_model(prompt_text, metadata)
        analysis_id = save_analysis_run(
            ingest_batch_id=ingest_batch_id,
            status="success",
            prompt_text=prompt_text,
            input_payload=input_payload,
            report=report,
            raw_response_text=raw_text,
            error_message="",
            metadata=metadata,
            tweet_count=input_payload.get("tweet_count") or 0,
        )
        marked_count = mark_tweets_analyzed(
            [tweet.get("tweet_id") or "" for tweet in input_payload.get("tweets") or []],
            analysis_id,
        )
        telegram_result = push_analysis_to_telegram(
            report=report,
            metadata=metadata,
            ingest_batch_id=ingest_batch_id,
            analysis_run_id=analysis_id,
            tweet_count=input_payload.get("tweet_count") or 0,
        )
        update_analysis_run_telegram_result(
            analysis_id,
            str(telegram_result.get("telegramStatus") or ""),
            str(telegram_result.get("telegramError") or ""),
        )
        return {
            "analysisRunId": analysis_id,
            "analysisStatus": "success",
            "analysisSummary": report.get("executive_summary") or "",
            "analysisError": "",
            "markedTweetCount": marked_count,
            **telegram_result,
        }
    except Exception as exc:  # noqa: BLE001
        analysis_id = save_analysis_run(
            ingest_batch_id=ingest_batch_id,
            status="failed",
            prompt_text=prompt_text,
            input_payload=input_payload,
            report=None,
            raw_response_text="",
            error_message=str(exc),
            metadata=metadata,
            tweet_count=input_payload.get("tweet_count") or 0,
        )
        update_analysis_run_telegram_result(analysis_id, "skipped", "")
        return {
            "analysisRunId": analysis_id,
            "analysisStatus": "failed",
            "analysisSummary": "",
            "analysisError": str(exc),
            "markedTweetCount": 0,
            "telegramStatus": "skipped",
            "telegramError": "",
        }
