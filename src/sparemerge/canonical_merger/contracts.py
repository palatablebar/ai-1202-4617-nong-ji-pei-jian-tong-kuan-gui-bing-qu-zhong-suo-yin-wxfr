from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareRankedEntry:
    spare_id: str
    spare_title: str
    machine_model: str
    agm_score: float
    agm_prob: float
    agm_sig_val: float
    agm_sig_src: str
    agm_fb_reason: str
    agm_dec_reason: str
    agm_ood: bool = False
    agm_exp_arm: str = ""
    agm_quote: str = ""
    agm_qstart: int = -1
    agm_qend: int = -1
    agm_members: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_agm_entry(self) -> Dict[str, Any]:
        agm_out: Dict[str, Any] = {
            "spare_id": self.spare_id,
            "title": self.spare_title,
            "machine_model": self.machine_model,
            "final_score": round(self.agm_score, 6),
            "calibrated_prob": round(self.agm_prob, 6),
            "signal": {
                "value": round(self.agm_sig_val, 6),
                "unit": "ppm",
                "source": self.agm_sig_src,
                "fallback_reason": self.agm_fb_reason,
            },
            "decision_reason": self.agm_dec_reason,
            "ood_rejected": self.agm_ood,
        }
        if self.agm_exp_arm:
            agm_out["assigned_arm"] = self.agm_exp_arm
        if self.agm_quote:
            agm_out["citation"] = {
                "quote": self.agm_quote,
                "start": self.agm_qstart,
                "end": self.agm_qend,
            }
        if self.agm_members:
            agm_out["cluster_members"] = list(self.agm_members)
        return agm_out


@dataclass(frozen=True)
class AgriSpareRankingPlan:
    agm_outcome_code: str
    agm_entries: Tuple[AgriSpareRankedEntry, ...] = field(default_factory=tuple)
    agm_quotas: Dict[str, int] = field(default_factory=dict)
    agm_exp_arm: str = ""
    agm_tripped: bool = False
    agm_trip_msg: str = ""
    agm_answer: str = ""

    def serialize_agm_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.agm_outcome_code,
            "canonical_spares": [e.serialize_agm_entry() for e in self.agm_entries],
            "quota_allocation": dict(self.agm_quotas),
            "experiment_arm": self.agm_exp_arm,
            "breaker_tripped": self.agm_tripped,
            "breaker_reason": self.agm_trip_msg,
            "grounded_answer": self.agm_answer,
        }
