"""
Finanza tool for CecioClaw dispatcher.
Wraps FinanceTracker as a tool that can be called by agents or directly via CLI.
"""

from typing import List, Dict, Any, Union, Optional
from logging import getLogger
import shlex
import sys
from pathlib import Path
import inspect

from tools.finanza.finance_tracker import FinanceTracker
from tools.finanza.lib import normalize_date
from core.dispatcher.base_tool import BaseTool, ToolResult
from core.common.exceptions import SecurityAccessDeniedError
from core.security.security_guard import SecurityGuard

logger = getLogger("cecioclaw.tools.finanza")


class FinanzaTool(BaseTool):
    """
    Strumento per la gestione di finanze e investimenti personali.

    AZIONI SUPPORTATE E PARAMETRI JSON:
    
    Storico:
      - balance: Dashboard rapida.
      - report: Analisi completa del portafoglio.
      - last: Mostra le ultime transazioni. Parametri opzionali: 'limit', 'type'.
    
    Transazioni:
      - entrata: Registra un'entrata. Parametri: 'amount', 'category', 'date' (opzionale), 'description' (opzionale), 'expected' (opzionale).
      - uscita: Registra una spesa. Parametri: 'amount', 'category', 'date' (opzionale), 'description' (opzionale), 'expected' (opzionale).
      - investimento: Registra un investimento. Parametri: 'amount', 'category', 'date' (opzionale), 'description' (opzionale).
      - annulla (o undo): Annulla l'ultima transazione inserita.
      - add: Aggiunge una transazione generica. Parametri obbligatori: 'date', 'type', 'category', 'amount'. Parametri opzionali: 'description', 'expected'.
      - edit: Modifica una transazione per ID. Parametro obbligatorio: 'id'. Parametri opzionali: 'date', 'type', 'category', 'amount', 'description'.
      - confirm: Converte un movimento 'expected' in effettivo. Parametro obbligatorio: 'id'. Parametri opzionali: 'date', 'amount', 'description'.
      - remove: Elimina una transazione per ID. Parametro obbligatorio: 'id'.
      
    Categorie & Portafoglio:
      - categories: Elenca le categorie.
      - add-category: Crea una nuova categoria. Parametri obbligatori: 'type' ('income', 'expense', o 'invested'), 'category'.
      - update-portfolio: Aggiorna il market value di una piattaforma. Parametri obbligatori: 'platform', 'value'. Parametro opzionale: 'description'.
      
    REGOLE IMPORTANTI:
    - L'importo (amount) deve SEMPRE essere un numero positivo.
    - Specifica SEMPRE tutti i parametri obbligatori per l'azione scelta.

    ARCHITETTURA DEI DATI E FORMATI:
    - transactions.csv: L'unica fonte di verità. Colonne: [id, data, tipo, categoria, importo, descrizione].
      * id: Intero incrementale generato automaticamente.
      * data: YYYY-MM-DD.
      * tipo: 'income', 'expense', 'expected' o 'invested'.
      * importo: Decimale o intero (sempre memorizzato e fornito come valore assoluto/positivo).
      * descrizione: Stringa (opzionale).
    - state.json: Memorizza dati esterni. Schema:
      * offset.base: Cassa iniziale prima del tracciamento.
      * offset.moneyfarm: Capitale investito inizialmente prima del tracciamento.
      * resoconti.saldo_<piattaforma>_attuale: Array di {date, value} per i valori di mercato (usato per il P&L).
    - categories.json: Dizionario con chiavi 'income', 'expense', 'invested', contenenti array di stringhe di categorie valide.
    """
    
    name = "finanza"
    alias = "finance_tracker"
    aliases = ["finance_tracker"]
    description = "Strumento per la gestione di finanze e investimenti personali."
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["balance", "report", "last", "add", "entrata", "uscita", "investimento", "annulla", "undo", "edit", "remove", "confirm", "categories", "add-category", "update-portfolio", "help"],
                "description": "L'azione da eseguire."
            },
            "id": {"type": "integer", "description": "ID univoco incrementale della transazione"},
            "date": {"type": "string", "description": "Data transazione nel formato YYYY-MM-DD"},
            "type": {"type": "string", "enum": ["income", "expense", "invested", "expected"], "description": "Tipo (income, expense, expected, invested)"},
            "category": {"type": "string", "description": "Categoria della transazione"},
            "amount": {"type": "number", "description": "Importo in modulo (mai mettere +/-)"},
            "description": {"type": "string", "description": "Descrizione della transazione"},
            "limit": {"type": "integer", "description": "Numero di transazioni da mostrare (per last)"},
            "platform": {"type": "string", "description": "Nome piattaforma di investimento (es. bitpanda, moneyfarm)"},
            "value": {"type": "number", "description": "Valore di mercato della piattaforma (per update-portfolio)"},
            "expected": {"type": "boolean", "description": "Se true, registra la transazione come movimento previsto anziché effettivo"}
        },
        "required": ["action"]
    }
    
    def get_primary_parameter(self) -> Optional[str]:
        """Return the primary CLI command parameter for finanza tool."""
        return "command"

    def get_reflex_criteria(self) -> str:
        """Return semantic criteria for Reflex Layer matching."""
        return "transazioni, transazione, mostrare le ultime transazioni, elenco movimenti contabili, visualizzare, registrare, modificare, cambiare tipo o eliminare spese, entrate, compensi ripetizioni, saldo, balance, portafoglio, investimenti e contabilità"

    def get_reflex_parameter_questions(self) -> Optional[Dict[str, Any]]:
        """Return parameter extraction questions for Reflex Layer."""
        return {
            "action": {
                "type": "choice",
                "instructions": "Quale operazione o azione specifica del tool finanza è richiesta?",
                "criteria": {
                    "edit": "modificare, cambiare tipo, aggiornare o correggere una transazione esistente",
                    "add": "registrare o aggiungere una nuova spesa, uscita o entrata",
                    "last": "vedere, mostrare o controllare le ultime transazioni registrate",
                    "balance": "consultare il saldo, balance rapido o totale del conto",
                    "confirm": "confermare una transazione prevista/expected convertendola in effettiva",
                    "remove": "eliminare o cancellare una transazione per ID",
                    "update_portfolio": "aggiornare il valore di mercato di piattaforme d'investimento (moneyfarm, bitpanda)",
                    "categories": "elencare le categorie disponibili",
                },
            },
            "type": {
                "type": "choice",
                "instructions": "Qual è la tipologia o stato della transazione finanziaria indicata o richiesta?",
                "criteria": {
                    "expected": "prevista, compenso futuro o non ancora incassato/saldato",
                    "income": "entrata effettiva, guadagno, incasso, compenso ripetizioni già pagato",
                    "expense": "spesa, uscita di denaro, acquisto o costo",
                    "invested": "investimento o trasferimento di capitale",
                },
            },
        }

    def __init__(self):
        """Initialize Finanza tool."""
        super().__init__()
        self.tracker = FinanceTracker()
        logger.debug("FinanzaTool initialized")
    
    def parse_cli_args(self, raw_args: Union[str, list, dict]) -> Dict[str, Any]:
        """Convert positional CLI commands into structured JSON dictionary matching parameters."""
        if isinstance(raw_args, dict):
            return raw_args

        if isinstance(raw_args, list):
            tokens = [str(x) for x in raw_args]
        elif isinstance(raw_args, str):
            try:
                tokens = shlex.split(raw_args) if raw_args.strip() else []
            except ValueError:
                tokens = raw_args.strip().split()
        else:
            tokens = str(raw_args).strip().split()

        if not tokens:
            return {"action": "help"}

        action_token = tokens[0].lower().replace("-", "_")

        if action_token in ("balance", "report", "categories", "help", "annulla", "undo"):
            return {"action": action_token}

        if action_token == "entrata":
            d: Dict[str, Any] = {"action": "entrata"}
            if len(tokens) > 1:
                try:
                    d["amount"] = float(tokens[1])
                except ValueError:
                    d["amount"] = tokens[1]
            if len(tokens) > 2:
                d["category"] = tokens[2]
            if len(tokens) > 3:
                cand_date = normalize_date(tokens[3])
                if cand_date:
                    d["date"] = tokens[3]
                    if len(tokens) > 4:
                        d["description"] = " ".join(tokens[4:])
                else:
                    d["description"] = " ".join(tokens[3:])
            return d

        if action_token == "uscita":
            d = {"action": "uscita"}
            if len(tokens) > 1:
                try:
                    d["amount"] = float(tokens[1])
                except ValueError:
                    d["amount"] = tokens[1]
            if len(tokens) > 2:
                d["category"] = tokens[2]
            if len(tokens) > 3:
                cand_date = normalize_date(tokens[3])
                if cand_date:
                    d["date"] = tokens[3]
                    if len(tokens) > 4:
                        d["description"] = " ".join(tokens[4:])
                else:
                    d["description"] = " ".join(tokens[3:])
            return d

        if action_token in ("investimento", "invested"):
            d = {"action": "investimento"}
            if len(tokens) > 1:
                try:
                    d["amount"] = float(tokens[1])
                except ValueError:
                    d["amount"] = tokens[1]
            if len(tokens) > 2:
                d["category"] = tokens[2]
            if len(tokens) > 3:
                cand_date = normalize_date(tokens[3])
                if cand_date:
                    d["date"] = tokens[3]
                    if len(tokens) > 4:
                        d["description"] = " ".join(tokens[4:])
                else:
                    d["description"] = " ".join(tokens[3:])
            return d

        if action_token == "add":
            d: Dict[str, Any] = {"action": "add"}
            if len(tokens) > 1:
                d["date"] = tokens[1]
            if len(tokens) > 2:
                d["type"] = tokens[2]
            if len(tokens) > 3:
                d["category"] = tokens[3]
            if len(tokens) > 4:
                try:
                    d["amount"] = float(tokens[4])
                except ValueError:
                    d["amount"] = tokens[4]
            if len(tokens) > 5:
                d["description"] = " ".join(tokens[5:])
            return d

        if action_token == "edit":
            d = {"action": "edit"}
            if len(tokens) > 1:
                try:
                    d["id"] = int(tokens[1])
                except ValueError:
                    d["id"] = tokens[1]
            if len(tokens) > 2 and tokens[2] != "-":
                d["date"] = tokens[2]
            if len(tokens) > 3 and tokens[3] != "-":
                d["category"] = tokens[3]
            if len(tokens) > 4 and tokens[4] != "-":
                try:
                    d["amount"] = float(tokens[4])
                except ValueError:
                    d["amount"] = tokens[4]
            if len(tokens) > 5:
                d["description"] = " ".join(tokens[5:])
            return d

        if action_token == "confirm":
            d = {"action": "confirm"}
            if len(tokens) > 1:
                try:
                    d["id"] = int(tokens[1])
                except ValueError:
                    d["id"] = tokens[1]
            if len(tokens) > 2 and tokens[2] != "-":
                d["date"] = tokens[2]
            if len(tokens) > 3 and tokens[3] != "-":
                try:
                    d["amount"] = float(tokens[3])
                except ValueError:
                    d["amount"] = tokens[3]
            if len(tokens) > 4:
                d["description"] = " ".join(tokens[4:])
            return d

        if action_token == "remove":
            d = {"action": "remove"}
            if len(tokens) > 1:
                try:
                    d["id"] = int(tokens[1])
                except ValueError:
                    d["id"] = tokens[1]
            return d

        if action_token == "last":
            d = {"action": "last"}
            if len(tokens) > 1:
                try:
                    d["limit"] = int(tokens[1])
                except ValueError:
                    d["limit"] = tokens[1]
            if len(tokens) > 2:
                d["type"] = tokens[2]
            return d

        if action_token in ("add_category", "addcategory"):
            d = {"action": "add-category"}
            if len(tokens) > 1:
                d["type"] = tokens[1]
            if len(tokens) > 2:
                d["category"] = tokens[2]
            return d

        if action_token in ("update_portfolio", "updateportfolio"):
            d = {"action": "update-portfolio"}
            if len(tokens) > 1:
                d["platform"] = tokens[1]
            if len(tokens) > 2:
                try:
                    d["value"] = float(tokens[2])
                except ValueError:
                    d["value"] = tokens[2]
            if len(tokens) > 3:
                d["description"] = " ".join(tokens[3:])
            return d

        # Custom or unknown command (e.g. 'main')
        return {"action": tokens[0], "args": tokens[1:]}

    async def execute(
        self,
        args: Dict[str, Any],
        agent_name: str = "default",
        execution_context: Optional[Any] = None,
    ) -> ToolResult:
        """Execute a finanza command received as structured JSON dictionary.

        Args:
            args: Dictionary containing 'action' and optional action parameters.
            agent_name: Name of the agent invoking the tool. Defaults to "default".
            execution_context: Optional ToolExecutionContext carrying sandbox boundary.

        Returns:
            ToolResult containing output of the finance operation or help/error text.
        """
        if not isinstance(args, dict):
            args = self.parse_cli_args(args)
        elif "command" in args and "action" not in args:
            args = self.parse_cli_args(args["command"])

        ctx = execution_context or (args.get("_execution_context") if isinstance(args, dict) else None) or (args.get("execution_context") if isinstance(args, dict) else None)
        active_tracker = self.tracker
        if ctx and getattr(ctx, "is_sandbox", False):
            ws_dir = getattr(ctx, "workspace_dir", None)
            if not ws_dir:
                raise SecurityAccessDeniedError("Access denied: Sandbox context missing workspace_dir")
            active_tracker = FinanceTracker(base_dir=ws_dir)
            for p in active_tracker.data_paths.values():
                SecurityGuard.assert_sandbox_safe(p, ctx)
        elif agent_name and agent_name not in ("default", ""):
            # Modello BaseTool context-aware: ricava la directory contabile dalle cartelle dell'agente chiamante
            try:
                from core.common.path_resolver import _get_agent_allowed_dirs
                allowed = _get_agent_allowed_dirs(agent_name)
                candidate_dir = None
                for d in allowed:
                    if (d / "transactions.csv").exists():
                        candidate_dir = d
                        break
                    elif d.name.lower() in ("contabilità", "contabilita") and d.exists():
                        candidate_dir = d
                        break
                if candidate_dir:
                    active_tracker = FinanceTracker(base_dir=candidate_dir)
            except Exception as e:
                logger.debug("Failed to resolve agent context directory for %s: %s", agent_name, e)

        if not args:
            if hasattr(active_tracker, "cmd_help"):
                res = active_tracker.cmd_help()
                out = await res if inspect.isawaitable(res) else res
                return ToolResult(success=True, output=str(out))
            return ToolResult(success=False, output="Nessuna azione specificata.", error="Missing action")

        action = str(args.get("action", "")).lower().replace('-', '_')
        if not action or action == "help":
            if hasattr(active_tracker, "cmd_help"):
                res = active_tracker.cmd_help()
                out = await res if inspect.isawaitable(res) else res
                return ToolResult(success=True, output=str(out))
            return ToolResult(success=False, output="Nessuna azione specificata.", error="Missing action")

        # Dispatch to internal tracker method
        method_name = f'cmd_{action}'
        method = getattr(active_tracker, method_name, None)

        if not method:
            return ToolResult(
                success=False,
                output=f"Error: Azione '{action}' non trovata nel tracker interno.",
                error=f"Azione '{action}' non trovata"
            )

        # Pass structured arguments directly, eliminating positional string adapter
        call_kwargs = {k: v for k, v in args.items() if k not in ("action", "_execution_context", "execution_context")}

        try:
            if "args" in call_kwargs:
                # Direct passthrough for custom arguments (e.g. legacy main or custom subcommands)
                result = method(call_kwargs["args"])
            else:
                result = method(**call_kwargs)

            if inspect.isawaitable(result):
                result = await result
            return ToolResult(success=True, output=str(result))
        except Exception as e:
            return ToolResult(success=False, output=f"❌ Errore contabile: {e}", error=str(e))


# Backwards compatibility alias
FinanceTrackerTool = FinanzaTool
