import json
import logging
import re
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)

DISALLOWED_SECURITY_PATTERNS = re.compile(
    r"\b(covert|bypass|breach|exploit|blind\s*spot|weakness|intrusion|break[- ]in|stealth|disable\s+alarm|security\s+vulnerability|hack|penetrate)\b",
    re.IGNORECASE,
)


def _check_policy_guardrail(question: str) -> str | None:
    if DISALLOWED_SECURITY_PATTERNS.search(question):
        return (
            "Request declined by platform safety policy: GeoTwin 3D only evaluates legitimate public "
            "accessibility, emergency egress connectivity, geospatial measurements, and visible exterior "
            "maintenance indicators. It cannot infer covert access routes, security blind spots, or "
            "physical security vulnerabilities."
        )
    return None


def build_grounded_context_summary(
    aoi: dict[str, Any],
    imagery: dict[str, Any],
    cv_result: dict[str, Any],
    safety: dict[str, Any],
    osm_context: dict[str, Any],
    twin_3d: dict[str, Any],
) -> dict[str, Any]:
    """Assemble compact, strictly factual geospatial context for LLM reasoning."""
    buildings_brief = [
        {
            "label": b["label"],
            "source_type": b["source_type"],
            "area_sqm": b["area_sqm"],
            "perimeter_m": b["perimeter_m"],
            "height_m": b["extruded_height_m"],
            "height_provenance": b["height_provenance"],
            "roof_shape": b["roof_shape"],
            "roof_provenance": b["roof_provenance"],
            "ground_elevation_m": b["ground_elevation_m"],
            "confidence": b["confidence"],
        }
        for b in twin_3d.get("buildings", [])[:15]
    ]
    return {
        "aoi": {
            "name": aoi.get("name"),
            "area_sqm": aoi.get("area_sqm"),
            "centroid": {"lat": aoi.get("centroid_lat"), "lon": aoi.get("centroid_lon")},
        },
        "imagery": {
            "provider": imagery.get("provider"),
            "zoom_level": imagery.get("zoom_level"),
            "resolution_m_per_px": imagery.get("resolution_m_per_px"),
            "tile_count": imagery.get("tile_count"),
        },
        "segmentation": {
            "model_id": cv_result.get("model_id"),
            "execution_backend": cv_result.get("execution_backend"),
            "building_coverage_pct": cv_result.get("building_coverage_pct"),
            "vegetation_coverage_pct": cv_result.get("vegetation_coverage_pct"),
            "cv_detected_count": cv_result.get("cv_detected_count"),
            "osm_documented_count": cv_result.get("osm_documented_count"),
            "fused_building_count": cv_result.get("fused_building_count"),
        },
        "buildings": buildings_brief,
        "safety": {
            "evacuation_connectivity_summary": safety.get("evacuation_connectivity_summary"),
            "egress_warnings": safety.get("egress_warnings", [])[:8],
            "maintenance_indicators": safety.get("maintenance_indicators", [])[:8],
        },
        "unavailable_fields": osm_context.get("unavailable_fields", []),
    }


def _deterministic_report_synthesis(context: dict[str, Any], user_question: str | None = None) -> dict[str, Any]:
    """
    Fact-strict synthesis directly grounded in measured, documented, inferred, and unavailable fields.
    Used when no external HF_TOKEN or local LLM runtime is enabled.
    """
    aoi = context["aoi"]
    seg = context["segmentation"]
    img = context["imagery"]
    safety = context["safety"]
    bldgs = context["buildings"]

    total_bldg_area = round(sum(b["area_sqm"] for b in bldgs), 2)
    summary_lines = [
        f"AOI '{aoi['name']}' covers {aoi['area_sqm']:.1f} m² centered at ({aoi['centroid']['lat']:.5f}, {aoi['centroid']['lon']:.5f}).",
        f"Imagery from {img['provider']} at zoom {img['zoom_level']} ({img['resolution_m_per_px']} m/px) was tiled and analyzed using {seg['model_id']} ({seg['execution_backend']}).",
        f"Identified {seg['fused_building_count']} building footprint(s) ({seg['cv_detected_count']} CV-detected, {seg['osm_documented_count']} OSM-documented) covering {seg['building_coverage_pct']}% of AOI ({total_bldg_area:.1f} m²), alongside {seg['vegetation_coverage_pct']}% estimated vegetation cover.",
        f"Egress evaluation: {safety['evacuation_connectivity_summary']}",
    ]

    if user_question:
        q_low = user_question.lower()
        if any(w in q_low for w in ("height", "floor", "level", "3d", "roof")):
            h_notes = [
                f"{b['label']}: {b['height_m']}m ({b['height_provenance']}), roof={b['roof_shape']} ({b['roof_provenance']})"
                for b in bldgs[:5]
            ]
            answer = "3D & Structural Height Breakdown:\n" + ("\n".join(f"- {n}" for n in h_notes) if h_notes else "No buildings detected.")
        elif any(w in q_low for w in ("safe", "egress", "evac", "exit", "fire", "hydrant", "maint")):
            warns = safety["egress_warnings"] + safety["maintenance_indicators"]
            answer = (
                f"{safety['evacuation_connectivity_summary']}\n"
                + ("\n".join(f"- {w}" for w in warns) if warns else "No egress distance warnings or aerial visual maintenance anomalies flagged.")
            )
        elif any(w in q_low for w in ("unavail", "missing", "door", "window", "stair", "interior")):
            answer = "Explicitly Unavailable Data (not fabricated):\n" + "\n".join(
                f"- {u}" for u in context["unavailable_fields"]
            )
        else:
            answer = " ".join(summary_lines)
    else:
        answer = " ".join(summary_lines)

    return {
        "engine": "deterministic_geospatial_synthesizer",
        "model_id": "grounded-rule-synthesizer (set HF_TOKEN for Hugging Face LLM)",
        "executive_summary": " ".join(summary_lines),
        "answer": answer,
        "key_findings": summary_lines,
        "egress_and_safety": safety["egress_warnings"] or ["No immediate public egress connectivity warnings flagged within AOI."],
        "maintenance_observations": safety["maintenance_indicators"] or ["No prominent aerial visual roof anomalies flagged; on-site inspection required for structural verification."],
        "data_limitations_and_unavailable": context["unavailable_fields"],
    }


async def generate_llm_reasoning(
    context: dict[str, Any],
    user_question: str | None = None,
) -> dict[str, Any]:
    """
    Run Hugging Face LLM orchestration & reasoning strictly over verified CV/geospatial context.
    """
    if user_question:
        blocked = _check_policy_guardrail(user_question)
        if blocked:
            return {
                "engine": "safety_guardrail",
                "model_id": "policy-filter",
                "executive_summary": blocked,
                "answer": blocked,
                "key_findings": [],
                "egress_and_safety": [],
                "maintenance_observations": [],
                "data_limitations_and_unavailable": context.get("unavailable_fields", []),
            }

    settings = get_settings()
    system_prompt = (
        "You are GeoTwin AI, a strict geospatial intelligence and building safety reasoning assistant. "
        "CRITICAL RULES:\n"
        "1. Rely ONLY on the verified JSON telemetry provided (measured, documented, inferred, or unavailable).\n"
        "2. NEVER invent building dimensions, doors, windows, stairs, materials, or imagery dates.\n"
        "3. Clearly distinguish MEASURED, DOCUMENTED, INFERRED, and UNAVAILABLE attributes.\n"
        "4. NEVER infer covert access routes, security blind spots, or security vulnerabilities.\n"
        "5. Output valid JSON with keys: executive_summary, answer, key_findings (list), "
        "egress_and_safety (list), maintenance_observations (list), data_limitations_and_unavailable (list)."
    )
    user_msg = (
        f"Verified Geospatial & CV Context:\n{json.dumps(context, indent=2)}\n\n"
        f"User Query: {user_question or 'Generate a structured building intelligence and safety assessment report.'}"
    )

    # Path 1: Hugging Face Inference API when HF_TOKEN is configured
    if settings.HF_TOKEN:
        try:
            from huggingface_hub import InferenceClient

            client = InferenceClient(model=settings.HF_LLM_MODEL_ID, token=settings.HF_TOKEN)
            resp = client.chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                max_tokens=settings.LLM_MAX_NEW_TOKENS,
                temperature=0.1,
            )
            content = resp.choices[0].message.content or ""
            parsed = _try_parse_json_response(content)
            parsed["engine"] = "huggingface_inference_api"
            parsed["model_id"] = settings.HF_LLM_MODEL_ID
            return parsed
        except Exception as exc:
            logger.warning("HF Inference API failed, falling back safely: %s", exc)

    # Path 2: Local Apple Silicon Hugging Face Transformers LLM if explicitly enabled
    if settings.LLM_USE_LOCAL_FALLBACK:
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer

            device = "mps" if torch.backends.mps.is_available() else "cpu"
            tokenizer = AutoTokenizer.from_pretrained(settings.HF_LLM_MODEL_ID)
            model = AutoModelForCausalLM.from_pretrained(
                settings.HF_LLM_MODEL_ID,
                torch_dtype=torch.float16 if device == "mps" else torch.float32,
            ).to(device)
            prompt_text = tokenizer.apply_chat_template(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_msg}],
                tokenize=False,
                add_generation_prompt=True,
            )
            inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
            outputs = model.generate(**inputs, max_new_tokens=settings.LLM_MAX_NEW_TOKENS, do_sample=False)
            gen = tokenizer.decode(outputs[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
            parsed = _try_parse_json_response(gen)
            parsed["engine"] = f"local_transformers ({device})"
            parsed["model_id"] = settings.HF_LLM_MODEL_ID
            return parsed
        except Exception as exc:
            logger.warning("Local transformers LLM fallback failed: %s", exc)

    # Path 3: Grounded deterministic synthesizer
    return _deterministic_report_synthesis(context, user_question)


def _try_parse_json_response(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            obj = json.loads(match.group(0))
            return {
                "executive_summary": str(obj.get("executive_summary", cleaned)),
                "answer": str(obj.get("answer", obj.get("executive_summary", cleaned))),
                "key_findings": list(obj.get("key_findings", [])),
                "egress_and_safety": list(obj.get("egress_and_safety", [])),
                "maintenance_observations": list(obj.get("maintenance_observations", [])),
                "data_limitations_and_unavailable": list(obj.get("data_limitations_and_unavailable", [])),
            }
        except Exception:
            pass
    return {
        "executive_summary": cleaned,
        "answer": cleaned,
        "key_findings": [],
        "egress_and_safety": [],
        "maintenance_observations": [],
        "data_limitations_and_unavailable": [],
    }
