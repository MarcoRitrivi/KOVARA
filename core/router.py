"""Router intelligente (master plan §5.2, strategia SMART).

Regole dichiarate, non occulte. Ogni scelta produce una motivazione testuale
che viene registrata nei log (§18) e restituita dall'API.

Fallback: se l'esperto primario non e' ammissibile si prova la catena
alternativa. Se nessuna opzione e' ammissibile il task fallisce con un motivo
esplicito; non viene invocato un esperto qualsiasi.

Nota: combinare esperti = sequenza di task, NON esecuzione simultanea di piu'
modelli sulla Jetson.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .config import ExpertSpec
from .model_manager import ModelManager, ModelUnavailable

log = logging.getLogger("kovara.router")

ROUTING_RULES: dict[str, list[str]] = {
    "code": ["coder", "general"],
    "general": ["general"],
    "vision": ["vision", "general"],
    "ocr": ["ocr", "vision", "general"],
    "embeddings": ["memory"],
    # Lettura di screenshot di pagine web (2026-11-27). Webreader e Vision condividono
    # lo stesso modello sulla Jetson: nessuno scambio tra i due, quindi il fallback e' reale
    # solo se il profilo Vision fosse separato. 'general' resta inammissibile perche'
    # non accetta immagini (il Router lo dichiara, non lo esegue).
    "web": ["webreader", "vision", "general"],
    # Nessun fallback: generare un'immagine con un esperto testuale sarebbe una
    # risposta falsa. Se 'image' non e' ammissibile il task fallisce con motivo
    # dichiarato (Router.NoExpertAvailable).
    "image": ["image"],
}

KNOWN_KINDS = tuple(ROUTING_RULES)

# Budget di risposta per kind. Non e' un vezzo: misurato il 2026-11-27 sugli screenshot
# delle pagine web, un modello con ragionamento esplicito esaurisce il budget prima di
# consegnare `content` (400 token -> content vuoto). 1200 e' il minimo con cui la
# risposta arriva davvero (casi misurati a 631 e 822 token).
DEFAULT_MAX_TOKENS = 1024
KIND_MAX_TOKENS: dict[str, int] = {"web": 1200}


def max_tokens_for_kind(kind: str) -> int:
    """Default dichiarato per kind: il Core lo applica quando il client non lo dice."""
    return KIND_MAX_TOKENS.get(kind, DEFAULT_MAX_TOKENS)


@dataclass
class Selection:
    expert: str
    kind: str
    motivation: str
    tried: list[str] = field(default_factory=list)


class NoExpertAvailable(Exception):
    def __init__(self, kind: str, tried: list[str], reasons: list[str],
                 capacity_contention: bool = False) -> None:
        super().__init__(f"nessun esperto disponibile per '{kind}': " + " | ".join(reasons))
        self.kind = kind
        self.tried = tried
        self.reasons = reasons
        # True se TUTTI i motivi sono di capacita' (esperto/host occupato): il task va rimesso
        # in coda, non trattato come errore. Misurato: senza questa distinzione 2 task su 4
        # fallivano dopo ~5 s di attesa sotto carico normale.
        self.capacity_contention = capacity_contention


class Router:
    def __init__(self, manager: ModelManager) -> None:
        self.manager = manager

    def candidates(self, kind: str, requested: str | None = None,
                   requires_image: bool = False) -> list[str]:
        if requested:
            # la richiesta esplicita ha priorita', poi il fallback della regola
            chain = [requested] + [c for c in ROUTING_RULES.get(kind, []) if c != requested]
            return chain
        return list(ROUTING_RULES.get(kind, ["general"]))

    def accepts_image(self, expert: str) -> bool:
        spec = self.manager.settings.experts.get(expert)
        return bool(spec and "image" in (spec.modalities or []))

    async def preview(self, kind: str, requested: str | None = None,
                      requires_image: bool = False) -> dict[str, Any]:
        """Anteprime di sola lettura: niente prenotazioni, nessuna esecuzione."""
        evaluated: list[dict[str, Any]] = []
        chosen: str | None = None
        for name in self.candidates(kind, requested, requires_image):
            if requires_image and not self.accepts_image(name):
                evaluated.append(
                    {"expert": name, "admissible": False, "reason": "non accetta immagini"}
                )
                continue
            try:
                ok, reason = await self.manager.evaluate(name)
            except ModelUnavailable as exc:
                ok, reason = False, exc.reason
            evaluated.append({"expert": name, "admissible": ok, "reason": reason})
            if ok and chosen is None:
                chosen = name
        return {
            "kind": kind,
            "requested": requested,
            "candidates": evaluated,
            "chosen": chosen,
            "motivation": f"kind={kind} -> {chosen}" if chosen else f"kind={kind}: nessun esperto ammissibile",
        }

    async def select(self, kind: str, requested: str | None = None,
                     requires_image: bool = False) -> Selection:
        tried: list[str] = []
        reasons: list[str] = []
        capacity_signals: list[bool] = []
        for name in self.candidates(kind, requested, requires_image):
            tried.append(name)
            if requires_image and not self.accepts_image(name):
                reasons.append(f"{name}: non accetta immagini")
                log.info("router scarta %s (non accetta immagini)", name)
                # Non e' un segnale di capacita': questo candidato non sarebbe ammissibile mai.
                # Non deve mascherare la contesa dell'esperto capace (misurato il 2026-11-25:
                # un task vision falliva per 3 tentativi perche' 'general: non accetta immagini'
                # annullava la classificazione di contesa su 'vision: host expert occupato').
                continue
            try:
                spec: ExpertSpec = await self.manager.admit(name)
            except ModelUnavailable as exc:
                reasons.append(f"{name}: {exc.reason}")
                capacity_signals.append(bool(getattr(exc, "transient", False)))
                log.info("router scarta %s (%s)", name, exc.reason)
                continue
            fallback_note = ""
            if tried[0] != name:
                fallback_note = f" (fallback dopo {', '.join(tried[:-1])})"
            motivation = (
                f"kind={kind} -> {name} perche' {spec.label}, "
                f"modello atteso {spec.model_id or 'n/d'}{fallback_note}"
            )
            return Selection(expert=name, kind=kind, motivation=motivation, tried=tried)
        raise NoExpertAvailable(
            kind, tried, reasons or ["nessun candidato dichiarato"],
            # Contesa di capacita' solo se TUTTI i candidati valutati per ammissione erano occupati.
            capacity_contention=bool(capacity_signals) and all(capacity_signals),
        )
