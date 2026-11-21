"""Unit and integration tests for FinanzaTool and FinanceTracker subsystem.

Comprehensive domain test suite covering:
- FinanzaTool / FinanceTrackerTool alias and initialization.
- FinanceTracker configuration loading and fallback defaults.
- FIFO backup rotation and atomic writing of transactions.csv.
- CSV parsing with UTF-8 BOM, UTF-8, and ANSI/CP1252 fallbacks.
- Actions: entrata, uscita, investimento with category and amount validation.
- Expected transaction flag (expected=True) and confirmation (/confirm).
- Undo / rollback (/annulla, /undo) and removal (/remove).
- Mutation responses containing real-time cash balance.
- Partial edit with skip-values ('-', '{}', '', None).
- Categories listing and addition with duplicate/conflict checks.
- Portfolio updates and P&L / balance / report generation.
- Corrupted categories.json and state.json recovery / backup restoration.
- ToolResult error catching.
- CLI argument parsing into structured execution arguments.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.finanza.finance_tracker import FinanceTracker
from tools.finanza.lib import (
    get_max_backups,
    load_csv,
    load_finanza_config,
    write_transactions_csv,
)
from tools.finanza.tool import FinanceTrackerTool, FinanzaTool
from core.dispatcher.base_tool import ToolResult


# ─── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture
def clean_tracker(tmp_path):
    """Fixture providing a fresh isolated FinanceTracker instance inside tmp_path."""
    contab_dir = tmp_path / "data" / "Contabilità"
    contab_dir.mkdir(parents=True, exist_ok=True)

    csv_path = contab_dir / "transactions.csv"
    csv_path.write_text("id,data,tipo,categoria,importo,descrizione\n", encoding="utf-8")

    state_path = contab_dir / "state.json"
    state_path.write_text(
        json.dumps({
            "offset": {"base": 1000, "moneyfarm": 500},
            "resoconti": {
                "saldo_bitpanda_attuale": [{"value": 1500, "note": "init"}],
                "saldo_moneyfarm_attuale": [{"value": 2000, "note": "init"}],
            }
        }),
        encoding="utf-8"
    )

    cat_path = contab_dir / "categories.json"
    cat_path.write_text(
        json.dumps({
            "categories": {
                "income": ["lavoro", "extra", "ripetizioni"],
                "expense": ["cibo", "casa", "giochi"],
                "invested": ["bitpanda", "moneyfarm"]
            }
        }),
        encoding="utf-8"
    )

    return FinanceTracker(base_dir=tmp_path)


# ─── 1. Tool Initialization & Help ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_finanza_tool_initialization_and_alias():
    """Verify FinanzaTool attributes and FinanceTrackerTool backwards compatibility."""
    tool = FinanzaTool()
    assert tool.name == "finanza"
    assert "finanze" in tool.description.lower()
    assert FinanceTrackerTool is FinanzaTool

    # Verify structured execution of help
    help_out = await tool.execute({"action": "help"}, "TestAgent")
    assert "Riccio Contabile" in str(help_out)
    assert "/balance" in str(help_out)

    # Verify positional CLI fallback execution of help
    help_cli = await tool.execute([], "TestAgent")
    assert "Riccio Contabile" in str(help_cli)


def test_finanza_tool_cli_arg_parsing():
    """Verify that parse_cli_args properly maps string commands to structured dicts."""
    tool = FinanzaTool()

    # Empty
    assert tool.parse_cli_args("") == {"action": "help"}

    # Balance / Report
    assert tool.parse_cli_args("balance") == {"action": "balance"}
    assert tool.parse_cli_args("report") == {"action": "report"}

    # Entrata
    d1 = tool.parse_cli_args("entrata 50 ripetizioni 2026-03-24 Lezione di matematica")
    assert d1 == {
        "action": "entrata",
        "amount": 50.0,
        "category": "ripetizioni",
        "date": "2026-03-24",
        "description": "Lezione di matematica",
    }

    # Uscita without date
    d2 = tool.parse_cli_args("uscita 15 cibo Pranzo veloce")
    assert d2 == {
        "action": "uscita",
        "amount": 15.0,
        "category": "cibo",
        "description": "Pranzo veloce",
    }

    # Investimento
    d3 = tool.parse_cli_args("investimento 200 bitpanda")
    assert d3 == {
        "action": "investimento",
        "amount": 200.0,
        "category": "bitpanda",
    }

    # Confirm
    d4 = tool.parse_cli_args("confirm 42 2026-03-25 100")
    assert d4 == {"action": "confirm", "id": 42, "date": "2026-03-25", "amount": 100.0}

    # Remove
    d5 = tool.parse_cli_args("remove 99")
    assert d5 == {"action": "remove", "id": 99}


# ─── 2. Configuration & Backup Rotation ───────────────────────────────────────


def test_finance_tracker_config_loading_and_defaults(tmp_path):
    """Verify configuration loading and max_backups fallback."""
    cfg = load_finanza_config(tmp_path / "non_existing.yaml")
    assert cfg == {}

    backups = get_max_backups(tmp_path / "non_existing.yaml")
    assert backups == 5

    test_yaml = tmp_path / "custom_config.yaml"
    test_yaml.write_text("max_backups: 8\ndata_dir: 'test_ws/contab'", encoding="utf-8")
    assert get_max_backups(test_yaml) == 8


def test_fifo_backup_rotation_and_atomic_write(tmp_path):
    """Verify FIFO rotation keeps exactly N backups and atomic write replaces cleanly."""
    csv_file = tmp_path / "transactions.csv"
    csv_file.write_text("id,data,tipo,categoria,importo,descrizione\n", encoding="utf-8")

    header = "id,data,tipo,categoria,importo,descrizione"
    transactions = [
        {"id": 1, "data": "2026-03-01", "tipo": "income", "categoria": "stipendio", "importo": 2000.0, "descrizione": "Stipendio"}
    ]

    with patch("tools.finanza.lib.get_max_backups", return_value=3):
        for i in range(5):
            write_transactions_csv(csv_file, header, transactions)

    backups = list((tmp_path / "backups").glob("transactions.csv.bak*"))
    assert len(backups) == 3


def test_csv_resilient_parsing_encodings(tmp_path):
    """Verify CSV parser correctly handles UTF-8 BOM, UTF-8, and fallback CP1252."""
    csv_bom = tmp_path / "bom.csv"
    csv_bom.write_bytes(
        "\ufeffid,data,tipo,categoria,importo,descrizione\n1,2026-01-01,income,lavoro,100,Test\n".encode("utf-8")
    )
    res_bom = load_csv(csv_bom)
    assert len(res_bom["transactions"]) == 1
    assert res_bom["transactions"][0]["importo"] == 100.0

    csv_cp = tmp_path / "cp.csv"
    csv_cp.write_bytes(
        "id,data,tipo,categoria,importo,descrizione\n1,2026-01-01,expense,caffè,2.5,Caffè espresso\n".encode("cp1252")
    )
    res_cp = load_csv(csv_cp)
    assert len(res_cp["transactions"]) == 1
    assert res_cp["transactions"][0]["categoria"] == "caffè"


# ─── 3. Transactions & Mutations ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_cmd_entrata_uscita_investimento(clean_tracker):
    """Test standard mutations and balance reflection."""
    ft = clean_tracker

    # 1. Entrata
    res_in = await ft.cmd_entrata(amount=100.0, category="ripetizioni", description="Lezione 1")
    assert "✅ Entrata registrata con successo!" in res_in
    assert "ID: 1" in res_in
    assert "€100.00" in res_in
    assert "1.100,00 €" in res_in  # Base 1000 + 100

    # 2. Uscita
    res_out = await ft.cmd_uscita(amount=30.0, category="cibo", description="Pizza")
    assert "✅ Uscita registrata con successo!" in res_out
    assert "ID: 2" in res_out
    assert "€30.00" in res_out
    assert "1.070,00 €" in res_out  # 1100 - 30

    # 3. Investimento
    res_inv = await ft.cmd_investimento(amount=200.0, platform="bitpanda", description="DCA mensile")
    assert "✅ Investimento registrato con successo!" in res_inv
    assert "ID: 3" in res_inv
    assert "Piattaforma: bitpanda" in res_inv
    assert "870,00 €" in res_inv  # 1070 - 200

    # 4. Expected transaction (flag expected=True)
    res_exp = await ft.cmd_entrata(amount=50.0, category="ripetizioni", expected=True, description="Attesa")
    assert "✅ Entrata (PREVISTA) registrata con successo!" in res_exp
    assert "Tipo: EXPECTED" in res_exp
    # Cash balance should not change with expected
    assert "870,00 €" in res_exp


@pytest.mark.asyncio
async def test_cmd_add_and_last(clean_tracker):
    """Test generic add command and last transactions summary."""
    ft = clean_tracker

    # Generic add
    res_add = await ft.cmd_add(
        date="2026-03-10",
        type="expense",
        category="giochi",
        amount=60.0,
        description="Steam game"
    )
    assert "✅ Transazione aggiunta con successo!" in res_add
    assert "ID: 1" in res_add
    assert "940,00 €" in res_add  # Base 1000 - 60

    # Last transactions
    res_last = await ft.cmd_last(limit=5)
    assert "ULTIME 1 TRANSAZIONI" in res_last
    assert "Steam game" in res_last


@pytest.mark.asyncio
async def test_cmd_confirm_and_edit_with_skip_values(clean_tracker):
    """Verify confirm and edit handle partial parameters and skip-values ('-', '{}', '', None)."""
    ft = clean_tracker

    # Add expected transaction
    await ft.cmd_entrata(amount=50.0, category="ripetizioni", description="Lezione attesa", expected=True)

    # Edit partial
    res_edit = await ft.cmd_edit(id=1, date="-", category="{}", amount=None, description="Lezione confermata!", type="{}")
    assert "✅ Transazione modificata con successo!" in res_edit
    assert "Lezione confermata!" in res_edit

    # Confirm
    res_conf = await ft.cmd_confirm(id=1, date="{}", amount="-", description="")
    assert "✅ Transazione convertita con successo!" in res_conf
    assert 'Tipo attuale: "INCOME"' in res_conf
    assert "1.050,00 €" in res_conf  # Base 1000 + 50


@pytest.mark.asyncio
async def test_cmd_annulla_and_remove(clean_tracker):
    """Verify undo (annulla) and remove actions."""
    ft = clean_tracker

    await ft.cmd_entrata(amount=100.0, category="extra")
    await ft.cmd_uscita(amount=40.0, category="cibo")

    # Undo last transaction (ID 2)
    res_undo = await ft.cmd_annulla()
    assert "✅ Ultima transazione annullata con successo!" in res_undo
    assert "ID rimosso: 2" in res_undo
    assert "1.100,00 €" in res_undo

    # Remove remaining transaction (ID 1)
    res_rem = await ft.cmd_remove(id=1)
    assert "✅ Transazione rimossa con successo!" in res_rem
    assert "ID rimosso: 1" in res_rem
    assert "1.000,00 €" in res_rem


@pytest.mark.asyncio
async def test_cmd_balance_and_report(clean_tracker):
    """Verify dashboard output from balance and report commands."""
    ft = clean_tracker

    await ft.cmd_entrata(amount=200.0, category="lavoro", date="2026-03-01")
    await ft.cmd_uscita(amount=50.0, category="cibo", date="2026-03-02")
    await ft.cmd_investimento(amount=100.0, platform="bitpanda", date="2026-03-03")

    # Balance
    balance_out = await ft.cmd_balance()
    assert "BALANCE RAPIDO" in balance_out
    assert "1 050,00" in balance_out  # 1000 + 200 - 50 - 100 = 1050
    assert "Investimenti" in balance_out

    # Report
    report_out = await ft.cmd_report()
    assert "REPORT PORTAFOGLIO COMPLETO" in report_out
    assert "RIEPILOGO FINANZIARIO ANNUALE" in report_out
    assert "1 050,00" in report_out


@pytest.mark.asyncio
async def test_cmd_categories_and_add_category(clean_tracker):
    """Verify listing and adding categories with validation."""
    ft = clean_tracker

    cats_out = await ft.cmd_categories()
    assert "Categorie Disponibili" in cats_out
    assert "ripetizioni" in cats_out

    # Add category
    res_add_cat = await ft.cmd_add_category(type="income", category="stipendio")
    assert "✅ Categoria aggiunta con successo!" in res_add_cat
    assert "stipendio" in ft.categories["categories"]["income"]

    # Reject duplicate / conflicting category
    res_dup = await ft.cmd_add_category(type="expense", category="stipendio")
    assert "Errore" in res_dup
    assert "esiste già" in res_dup


@pytest.mark.asyncio
async def test_cmd_update_portfolio(clean_tracker):
    """Verify updating market values in state.json."""
    ft = clean_tracker

    res_up = await ft.cmd_update_portfolio(platform="bitpanda", value=1800.0, description="Mercato salito")
    assert "PORTFOLIO AGGIORNATO" in res_up
    assert "1800" in res_up

    state = ft._load_state()
    history = state["resoconti"]["saldo_bitpanda_attuale"]
    assert history[-1]["value"] == 1800.0


# ─── 4. Corruption Recovery & Robustness ──────────────────────────────────────


def test_corrupted_categories_raises_or_restores(tmp_path):
    """Verify corrupted categories file triggers recovery from .bak or diagnostic copy."""
    cat_dir = tmp_path / "data" / "Contabilità"
    cat_dir.mkdir(parents=True, exist_ok=True)
    cat_path = cat_dir / "categories.json"
    bak_path = cat_dir / "categories.json.bak"

    # With .bak available
    cat_path.write_text("MALFORMED JSON {{{", encoding="utf-8")
    valid_data = {"categories": {"income": ["stipendio"], "expense": [], "invested": []}}
    bak_path.write_text(json.dumps(valid_data), encoding="utf-8")

    ft = FinanceTracker(base_dir=tmp_path)
    assert ft.categories == valid_data

    # Without .bak available
    bak_path.unlink()
    cat_path.write_text("CORRUPTED { INVALID ]]", encoding="utf-8")

    with pytest.raises(RuntimeError) as exc_info:
        FinanceTracker(base_dir=tmp_path)
    assert "File contabile corrotto" in str(exc_info.value)

    diag_files = list(cat_dir.glob("categories.json.corrupted.*")) + list((cat_dir / "backups").glob("categories.json.corrupted.*"))
    assert len(diag_files) >= 1


@pytest.mark.asyncio
async def test_finanza_tool_catches_exception_and_returns_tool_result():
    """Verify FinanzaTool.execute catches internal tracker exceptions and returns ToolResult(success=False)."""
    tool = FinanzaTool()

    with patch.object(tool.tracker, "cmd_add", side_effect=ValueError("Invalid transaction")):
        res = await tool.execute({
            "action": "add",
            "date": "2026-09-25",
            "type": "expense",
            "category": "cibo",
            "amount": 10.5
        })

        assert isinstance(res, ToolResult)
        assert res.success is False
        assert "Errore contabile" in res.output
        assert "Invalid transaction" in res.error
