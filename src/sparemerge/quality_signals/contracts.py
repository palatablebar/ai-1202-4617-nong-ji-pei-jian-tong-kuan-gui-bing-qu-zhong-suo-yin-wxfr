from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class AgriSpareTelemetryPoint:
    spare_id: str
    agm_obs_val: float
    agm_obs_unit: str
    agm_schema_ver: str
    agm_sampled_at: str
    agm_arrived_at: str
    agm_exp_arm: str = ""
    agm_arm_impr: int = 0
    agm_arm_fail: int = 0

    def serialize_agm_point(self) -> Dict[str, Any]:
        return {
            "spare_id": self.spare_id,
            "raw_value": self.agm_obs_val,
            "unit": self.agm_obs_unit,
            "schema_ver": self.agm_schema_ver,
            "sampled_at": self.agm_sampled_at,
            "ingested_at": self.agm_arrived_at,
            "arm": self.agm_exp_arm,
            "exposures": self.agm_arm_impr,
            "failures": self.agm_arm_fail,
        }


@dataclass(frozen=True)
class AgriSpareResolvedSignal:
    spare_id: str
    agm_canon_val: float
    agm_obs_unit: str
    agm_zscore: float
    agm_src_kind: str
    agm_schema_ver: str
    agm_fb_reason: str = ""
    agm_decay: float = 1.0

    def serialize_agm_signal(self) -> Dict[str, Any]:
        return {
            "spare_id": self.spare_id,
            "canonical_value": round(self.agm_canon_val, 6),
            "unit": self.agm_obs_unit,
            "z_score": round(self.agm_zscore, 6),
            "source_kind": self.agm_src_kind,
            "schema_ver": self.agm_schema_ver,
            "fallback_reason": self.agm_fb_reason,
            "decay_factor": round(self.agm_decay, 6),
        }


@dataclass(frozen=True)
class AgriSpareGuardrailSummary:
    agm_ctrl_n: int = 0
    agm_trt_n: int = 0
    agm_trt_fail: int = 0
    agm_chi2: float = 0.0
    agm_fail_rate: float = 0.0
    agm_breached: bool = False
    agm_breach_msg: str = ""

    def serialize_agm_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.agm_ctrl_n,
            "treatment_exposures": self.agm_trt_n,
            "treatment_failures": self.agm_trt_fail,
            "srm_chi2": round(self.agm_chi2, 6),
            "failure_rate": round(self.agm_fail_rate, 6),
            "breached": self.agm_breached,
            "breach_reason": self.agm_breach_msg,
        }


@dataclass(frozen=True)
class AgriSpareSignalBundle:
    agm_tel_gen: int
    agm_active_schema: str
    agm_signals: Dict[str, AgriSpareResolvedSignal] = field(default_factory=dict)
    agm_guardrail: AgriSpareGuardrailSummary = field(default_factory=AgriSpareGuardrailSummary)

    def serialize_agm_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.agm_tel_gen,
            "active_schema": self.agm_active_schema,
            "signals": {k: v.serialize_agm_signal() for k, v in sorted(self.agm_signals.items())},
            "guardrail": self.agm_guardrail.serialize_agm_guardrail(),
        }
