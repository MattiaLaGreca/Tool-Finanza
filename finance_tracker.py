"""
Finance Tracker - Business logic for accounting management.
Ported from Node.js scripts to Python (1:1 JS Parity).

This module provides the FinanceTracker class with methods for each command:
- balance: Quick dashboard
- report: Full portfolio analysis
- add: Add transaction
- categories: List categories
- add-category: Add new category
- confirm: Confirm expected transaction
- last: Show last N transactions
- remove: Remove transaction
- update-portfolio: Update investment market value
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Union
from datetime import datetime

logger = logging.getLogger("cecioclaw.tools.finanza")

try:
    from .lib import (
        get_data_paths,
        load_csv,
        write_transactions_csv,
        normalize_date,
        normalize_category,
        format_category,
        get_effective_type,
        validate_category,
        validate_amount,
        get_portfolio_snapshot,
        calc_annual_data,
        calc_monthly_stats,
        calc_expenses_by_category,
        calc_cash_balance,
        calc_emergency_fund,
        calc_cash_allocation,
        calc_investment_pl,
        calc_concentration_risk,
        calc_expected_total,
        calc_investment_cost_basis,
        parse_market_values_from_state,
        get_current_month_key,
        get_previous_month_key,
        round2,
        fmt_euro,
        pct_str,
        TYPE_LABELS,
        TYPE_LABELS_PLURAL,
        CONFIG,
        format_currency_eur,
        rotate_backups
    )
except ImportError:
    # Fallback for direct execution (not as package)
    import sys
    from pathlib import Path
    _ft_dir = Path(__file__).parent
    if str(_ft_dir) not in sys.path:
        sys.path.insert(0, str(_ft_dir))
    from lib import (
        get_data_paths,
        load_csv,
        write_transactions_csv,
        normalize_date,
        normalize_category,
        format_category,
        get_effective_type,
        validate_category,
        validate_amount,
        get_portfolio_snapshot,
        calc_annual_data,
        calc_monthly_stats,
        calc_expenses_by_category,
        calc_cash_balance,
        calc_emergency_fund,
        calc_cash_allocation,
        calc_investment_pl,
        calc_concentration_risk,
        calc_expected_total,
        calc_investment_cost_basis,
        parse_market_values_from_state,
        get_current_month_key,
        get_previous_month_key,
        round2,
        fmt_euro,
        pct_str,
        TYPE_LABELS,
        TYPE_LABELS_PLURAL,
        CONFIG,
        format_currency_eur,
        rotate_backups,
    )


class FinanceTracker:
    """Main finance tracker class with all command implementations."""
    
    def __init__(self, base_dir: Optional[Path] = None):
        """
        Initialize FinanceTracker.
        """
        self.base_dir = base_dir
        self.data_paths = get_data_paths(base_dir)
        self.categories = self._load_categories()

    @staticmethod
    def _is_expected_flag(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ('true', '1', 'yes', 'si', 'previsto', 'prevista', 'expected')
        return False

    def _get_cash_balance(self, transactions: Optional[List[Dict]] = None) -> float:
        """Calcola il saldo cassa attuale comprensivo di offset."""
        if transactions is None:
            _, transactions = self._load_transactions()
        state = self._load_state()
        offset_base = state.get('offset', {}).get('base', 0)
        return calc_cash_balance(transactions, offset_base)

    
    def _safe_load_accounting_json(self, path: Path, default_factory: Any) -> Dict:
        """Safely load a JSON accounting file with corruption protection and backup restoration."""
        if not path.exists():
            return default_factory() if callable(default_factory) else default_factory

        raw_bytes = None
        try:
            raw_bytes = path.read_bytes()
            content = raw_bytes.decode("utf-8")
            return json.loads(content)
        except (json.JSONDecodeError, UnicodeDecodeError, Exception) as err:
            logger.error("Corruption detected in accounting file %s: %s", path, err)

            # Check for backup file (.bak)
            bak_path = path.with_name(f"{path.name}.bak")
            alt_bak_path = path.with_suffix(f"{path.suffix}.bak")
            backup_to_try = bak_path if bak_path.exists() else (alt_bak_path if alt_bak_path.exists() else None)

            if backup_to_try and backup_to_try.exists():
                try:
                    bak_content = backup_to_try.read_text(encoding="utf-8")
                    data = json.loads(bak_content)
                    logger.warning("File contabile %s ripristinato con successo dal backup %s!", path, backup_to_try)
                    return data
                except Exception as bak_err:
                    logger.error("Anche il file di backup %s è illeggibile: %s", backup_to_try, bak_err)

            # Save diagnostic copy of corrupted file
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            corrupted_path = path.with_name(f"{path.name}.corrupted.{timestamp}")
            try:
                if raw_bytes is not None:
                    corrupted_path.write_bytes(raw_bytes)
                else:
                    corrupted_path.write_bytes(path.read_bytes())
                logger.warning("Salvata copia diagnostica del file corrotto in %s", corrupted_path)
            except Exception as diag_err:
                logger.error("Impossibile salvare la copia diagnostica per %s: %s", path, diag_err)

            raise RuntimeError(f"File contabile corrotto: {path}. Non sovrascrivere!")

    def _load_categories(self) -> Dict:
        """Load categories.json safely with corruption protection."""
        categories_path = self.data_paths['categories']
        template_path = Path(__file__).parent / 'categories.json'

        def default_factory():
            if template_path.exists():
                try:
                    return json.loads(template_path.read_text(encoding='utf-8'))
                except Exception as e:
                    logger.warning("Could not read template categories.json: %s", e)
            return {'categories': {'income': [], 'expense': [], 'invested': []}}

        return self._safe_load_accounting_json(
            categories_path,
            default_factory
        )

    def _save_categories(self) -> None:
        """Save categories.json with automatic .bak backup."""
        categories_path = self.data_paths['categories']
        template_path = (Path(__file__).parent / 'categories.json').resolve()
        if categories_path.resolve() == template_path:
            raise PermissionError(f"Attempted to overwrite package template {template_path} from tracker instance")

        categories_path.parent.mkdir(parents=True, exist_ok=True)
        if categories_path.exists():
            try:
                bak_path = categories_path.with_name(f"{categories_path.name}.bak")
                bak_path.write_bytes(categories_path.read_bytes())
            except Exception as e:
                logger.debug("Failed creating categories.json.bak: %s", e)
        categories_path.write_text(json.dumps(self.categories, indent=2, ensure_ascii=False), encoding='utf-8')

    def _load_state(self) -> Dict:
        """Load state.json safely with corruption protection."""
        state_path = self.data_paths['state']
        return self._safe_load_accounting_json(
            state_path,
            lambda: {'offset': {'base': 0}, 'resoconti': {}}
        )
    
    def _load_transactions(self) -> tuple:
        """Load transactions from CSV."""
        csv_path = self.data_paths['csv']
        if not csv_path.exists():
            return ('id,data,tipo,categoria,importo,descrizione', [])
        
        result = load_csv(csv_path)
        return result['header'], result['transactions']
    
    # =========================================================================
    # COMMANDS
    # =========================================================================
    
    async def cmd_help(self, *args, **kwargs) -> str:
        """Show help message."""
        return """🦔 Finanza - Riccio Contabile 📊

Comandi disponibili:
  /balance              → Dashboard rapida
  /entrata <importo> <categoria> [data] [descrizione] → Registra un'entrata
  /uscita <importo> <categoria> [data] [descrizione]  → Registra un'uscita
  /investimento <importo> <piattaforma> [data] [desc] → Registra un investimento
  /annulla (o /undo)                                   → Annulla l'ultima transazione
  /report               → Report completo portafoglio
  /add <data> <tipo> <categoria> <importo> [descrizione] → Aggiungi transazione
  /categories           → Lista categorie
  /add-category <tipo> <categoria> → Aggiungi categoria
  /confirm <ID> [data]  → Conferma transazione attesa
  /last [N] [tipo]      → Ultime N transazioni
  /remove <ID>          → Rimuovi transazione
  /update-portfolio <piattaforma> <valore> [note] → Aggiorna valore investimento"""
    
    async def cmd_balance(self, *args, **kwargs) -> str:
        """Quick balance dashboard."""
        header, transactions = self._load_transactions()
        state = self._load_state()
        
        offset_base = state.get('offset', {}).get('base', 0)
        snapshot = get_portfolio_snapshot(transactions, state, offset_base)
        
        cash_balance = snapshot['cashBalance']
        total_market_value = snapshot['totalMarketValue']
        investment_pl = snapshot['investmentPL']
        emergency_fund = snapshot['emergencyFund']
        expected_total = snapshot['expectedTotal']
        monthly_stats = snapshot['monthlyStats']
        
        total_pl = round2(sum(pl['pl'] for pl in investment_pl.values()))
        
        lines = []
        lines.append('🦔 BALANCE RAPIDO\n')
        lines.append(f'💳 Saldo: {fmt_euro(cash_balance)}')
        lines.append(f'🔮 Saldo previsto: {fmt_euro(cash_balance + expected_total)}')
        
        pl_sign = '+' if total_pl >= 0 else ''
        lines.append(f'📈 Investimenti: {fmt_euro(total_market_value)} (P&L: {pl_sign}{fmt_euro(abs(total_pl))})')
        
        if emergency_fund is not None:
            if emergency_fund >= 6:
                lines.append(f'🛡️ Emergency fund: {emergency_fund:.1f} mesi')
            elif emergency_fund >= 3:
                lines.append(f'⚡ Emergency fund: {emergency_fund:.1f} mesi')
            else:
                lines.append(f'🚨 Emergency fund: {emergency_fund:.1f} mesi!')
        
        current_month_key = get_current_month_key()
        if current_month_key in monthly_stats and monthly_stats[current_month_key]['expected'] > 0:
            current_month_expected = monthly_stats[current_month_key]['expected']
            lines.append(f'📅 Previste: {fmt_euro(current_month_expected)}')
        
        current_net = monthly_stats.get(current_month_key, {}).get('net', 0)
        if current_month_key in monthly_stats:
            lines.append(f'📈 Mese corrente: {"+" if current_net >= 0 else ""}{fmt_euro(current_net)} netti')
            
            prev_month_key = get_previous_month_key(current_month_key)
            prev_net = monthly_stats.get(prev_month_key, {}).get('net', 0)
            if prev_month_key in monthly_stats and prev_net != 0:
                diff = round2(current_net - prev_net)
                pct_diff = round2((diff / abs(prev_net)) * 100)
                lines.append(f'   vs mese prec: {"+" if diff >= 0 else ""}{fmt_euro(diff)} ({pct_str(pct_diff)})')
            elif prev_month_key in monthly_stats and prev_net == 0 and current_net != 0:
                lines.append(f'   vs mese prec: nuovo movimento ({("positivo" if current_net > 0 else "negativo")})')
        
        lines.append('')
        return '\n'.join(lines)
    
    async def cmd_report(self, *args, **kwargs) -> str:
        """Full portfolio report."""
        header, transactions = self._load_transactions()
        state = self._load_state()
        
        offset_base = state.get('offset', {}).get('base', 0)
        moneyfarm_offset = state.get('offset', {}).get('moneyfarm', 0)
        snapshot = get_portfolio_snapshot(transactions, state, offset_base, moneyfarm_offset)
        
        annual_data = calc_annual_data(transactions)
        expenses_by_category = calc_expenses_by_category(transactions)
        
        cash_balance = snapshot['cashBalance']
        monthly_stats = snapshot['monthlyStats']
        investment_pl = snapshot['investmentPL']
        emergency_fund = snapshot['emergencyFund']
        total_market_value = snapshot['totalMarketValue']
        expected_total = snapshot['expectedTotal']
        
        cash_allocation_pct = calc_cash_allocation(cash_balance, total_market_value)
        concentration_alerts = calc_concentration_risk(snapshot['investmentMarketValues'])
        
        expected_count = sum(1 for t in transactions if t['tipo'] == 'expected')
        
        lines = []
        lines.append('🦔 REPORT PORTAFOGLIO COMPLETO\n')
        lines.append('═' * 60)
        
        # BALANCE RAPIDO
        total_pl = round2(sum(pl['pl'] for pl in investment_pl.values()))
        lines.append(f'💳 Saldo cash: {fmt_euro(cash_balance)}')
        pl_sign = '+' if total_pl >= 0 else ''
        lines.append(f'📈 Investimenti: {fmt_euro(total_market_value)} (P&L: {pl_sign}{fmt_euro(abs(total_pl))})')
        if emergency_fund is not None and emergency_fund >= 6:
            lines.append(f'🛡️ Emergency fund: {emergency_fund:.1f} mesi')
        if expected_total > 0:
            lines.append(f'📅 Previste non confermate: {fmt_euro(expected_total)} ({expected_count} transazioni)')
        
        # 1. Riepilogo finanziario annuale
        lines.append('\n📊 RIEPILOGO FINANZIARIO ANNUALE\n')
        for year in sorted(annual_data.keys(), reverse=True):
            y = annual_data[year]
            lines.append(f'   {year}:')
            lines.append(f'      Entrate:  {fmt_euro(y.get("entrate", 0))}')
            lines.append(f'      Uscite:   {fmt_euro(y.get("uscite", 0))}')
            for key, val in y.items():
                if str(key).startswith('inv_'):
                    platform = key[4:].replace('_', ' ')
                    lines.append(f'      {platform}: {fmt_euro(val)}')
            lines.append(f'      Netto:    {fmt_euro(y.get("net", 0))}\n')
        
        # 2. Spese per categoria (top 5)
        lines.append('═' * 60)
        lines.append('\n💸 SPESE PER CATEGORIA (Top 5)\n')
        sorted_categories = sorted(expenses_by_category.items(), key=lambda x: x[1], reverse=True)[:5]
        for i, (cat, amount) in enumerate(sorted_categories):
            lines.append(f'   {i + 1}. {cat.ljust(20)} {fmt_euro(amount).rjust(10)}')
        
        # 3. P&L per piattaforma
        lines.append('═' * 60)
        lines.append('\n💹 INVESTIMENTI — P&L DETTAGLIATO\n')
        for platform, pl in investment_pl.items():
            sign = '+' if pl['pl'] >= 0 else ''
            lines.append(f'   {platform}:')
            lines.append(f'      Market Value: {fmt_euro(pl["marketValue"])}')
            lines.append(f'      Cost Basis:   {fmt_euro(pl["costBasis"])}')
            if pl.get('pl_pct') is not None and pl['pl_pct'] != 0:
                lines.append(f'      P&L:          {sign}{fmt_euro(abs(pl["pl"]))} ({sign}{pct_str(pl["pl_pct"])})\n')
            else:
                lines.append('')
                
        # 4. Metriche di salute
        lines.append('═' * 60)
        lines.append('\n📊 METRICHE DI SALUTE\n')
        if emergency_fund is not None:
            label = '✅' if emergency_fund >= 6 else '⚠️' if emergency_fund >= 3 else '🚨'
            lines.append(f'   {label} Emergency Fund: {emergency_fund:.1f} mesi di spese coperte')
            
        cash_target = 30
        if cash_allocation_pct is not None:
            deviation = abs(cash_allocation_pct - cash_target)
            if deviation > 5:
                lines.append(f'   ⚠️ Rebalancing Signal: Cash {pct_str(cash_allocation_pct)} lontano dal target {pct_str(cash_target)} (scostamento: {pct_str(deviation)})')
            else:
                lines.append(f'   💰 Cash Allocation: {pct_str(cash_allocation_pct)} (entro range target ±5%)')
                
        months_sorted = sorted(monthly_stats.keys())
        if len(months_sorted) >= 2:
            last6 = months_sorted[-6:]
            lines.append('\n   📈 Savings Rate % (ultimi 6 mesi):')
            for mk in last6:
                m = monthly_stats[mk]
                rate = round2((m['invested'] / m['income']) * 100) if m['income'] > 0 else 0
                lines.append(f'      {mk}: {pct_str(rate).rjust(7)}')
                
            if len(last6) >= 2:
                last_mk = last6[-1]
                prev_mk = last6[-2]
                rate_last = (monthly_stats[last_mk]["invested"] / monthly_stats[last_mk]["income"]) if monthly_stats[last_mk]["income"] > 0 else 0
                rate_prev = (monthly_stats[prev_mk]["invested"] / monthly_stats[prev_mk]["income"]) if monthly_stats[prev_mk]["income"] > 0 else 0
                diff_rate = round2((rate_last - rate_prev) * 100)
                
                if diff_rate > 0:
                    trend_emoji, trend_label = '📈', 'in aumento'
                elif diff_rate < 0:
                    trend_emoji, trend_label = '📉', 'in calo'
                else:
                    trend_emoji, trend_label = '➡️', 'stabile'
                
                lines.append(f'      Trend: {trend_emoji} {trend_label} ({"+" if diff_rate >= 0 else ""}{pct_str(diff_rate)})')
        
        if expected_total > 0 and expected_count > 0:
            lines.append('\n   📅 Transazioni previste non confermate:')
            lines.append(f'      Totale: {fmt_euro(expected_total)} ({expected_count} transazioni)')
            
        if concentration_alerts:
            lines.append('\n   ⚠️ ALERT Concentrazione Rischio:')
            for a in concentration_alerts:
                lines.append(f'      {a["warning"]}')
                
        # 5. Trend mensile dettagliato
        lines.append('═' * 60)
        lines.append('\n📈 TREND MENSILE DETTAGLIATO — Ultimi 6 mesi\n')
        last6_months = months_sorted[-6:]
        for i, mk in enumerate(last6_months):
            m = monthly_stats[mk]
            line = f'   {mk}: Entrate {fmt_euro(m["income"])} | Uscite {fmt_euro(m["expense"])} | Investiti {fmt_euro(m["invested"])} | Netto: {"+" if m["net"] >= 0 else "-"}{fmt_euro(abs(m["net"]))}'
            if i > 0:
                prev_mk = last6_months[i - 1]
                prev = monthly_stats[prev_mk]
                income_diff = round2(m["income"] - prev.get("income", 0))
                expense_diff = round2(m["expense"] - prev.get("expense", 0))
                
                income_pct = pct_str((income_diff / abs(prev.get("income", 1) or 1)) * 100)
                expense_pct = pct_str((expense_diff / abs(prev.get("expense", 1) or 1)) * 100)
                
                line += f'\n| vs mese prec: Entrate {"+" if income_diff >= 0 else ""}{fmt_euro(income_diff)} ({income_pct})'
                line += f', Uscite {"+" if expense_diff >= 0 else ""}{fmt_euro(expense_diff)} ({expense_pct})'
            lines.append(line)
            
        # Confronto anno su anno
        lines.append('\n   📊 CONFRONTO ANNUALE:\n')
        years = sorted(annual_data.keys())
        if len(years) >= 2:
            last_year = years[-1]
            prev_year = years[-2]
            y_last = annual_data[last_year]
            y_prev = annual_data[prev_year]
            
            lines.append(f'   {last_year} vs {prev_year}:')
            entrate_diff = y_last.get("entrate", 0) - y_prev.get("entrate", 0)
            uscite_diff = y_last.get("uscite", 0) - y_prev.get("uscite", 0)
            net_diff = y_last.get("net", 0) - y_prev.get("net", 0)
            
            entrate_pct = pct_str((entrate_diff / abs(y_prev.get("entrate", 1) or 1)) * 100)
            uscite_pct = pct_str((uscite_diff / abs(y_prev.get("uscite", 1) or 1)) * 100)
            net_pct = pct_str((net_diff / abs(y_prev.get("net", 1) or 1)) * 100)
            
            lines.append(f'      Entrate: {"+" if entrate_diff >= 0 else ""}{fmt_euro(entrate_diff)} ({entrate_pct})')
            lines.append(f'      Uscite:  {"+" if uscite_diff >= 0 else ""}{fmt_euro(uscite_diff)} ({uscite_pct})')
            lines.append(f'      Netto:   {"+" if net_diff >= 0 else ""}{fmt_euro(net_diff)} ({net_pct})\n')
            
        lines.append('═' * 60)
        lines.append('\n🦔 Fine Report\n')
        
        return '\n'.join(lines)
    
    async def cmd_add(
        self,
        *pos_args,
        date: Optional[str] = None,
        type: Optional[str] = None,
        category: Optional[str] = None,
        amount: Optional[Union[float, int, str]] = None,
        description: str = "",
        expected: bool = False,
        **kwargs
    ) -> str:
        """Add a new transaction."""
        data_str = None
        tipo = None
        categoria_raw = None
        importo_val = None
        descrizione = ""

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                data_str = first.get('date') or first.get('data')
                tipo = first.get('type') or first.get('tipo')
                categoria_raw = first.get('category') or first.get('categoria')
                importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                descrizione = first.get('description') or first.get('descrizione', '')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) < 4:
                    return '🦔 Usage: /add <data> <tipo> <categoria> <importo> [descrizione]'
                data_str = str(raw_list[0])
                tipo = str(raw_list[1])
                categoria_raw = str(raw_list[2])
                importo_val = raw_list[3]
                descrizione = ' '.join(str(x) for x in raw_list[4:]).strip('"') if len(raw_list) > 4 else ''
            else:
                raw_list = list(pos_args)
                if len(raw_list) < 4:
                    return '🦔 Usage: /add <data> <tipo> <categoria> <importo> [descrizione]'
                data_str = str(raw_list[0])
                tipo = str(raw_list[1])
                categoria_raw = str(raw_list[2])
                importo_val = raw_list[3]
                descrizione = ' '.join(str(x) for x in raw_list[4:]).strip('"') if len(raw_list) > 4 else ''
        else:
            data_str = date or kwargs.get('data')
            tipo = type or kwargs.get('tipo')
            categoria_raw = category or kwargs.get('categoria')
            importo_val = amount if amount is not None else kwargs.get('importo')
            descrizione = description or kwargs.get('descrizione', '')

        if not data_str or not tipo or not categoria_raw or importo_val is None:
            return '🦔 Usage: /add <data> <tipo> <categoria> <importo> [descrizione]'

        data_str = str(data_str).strip()
        tipo = str(tipo).lower().strip()
        exp_flag = False
        if pos_args and isinstance(pos_args[0], dict):
            exp_flag = self._is_expected_flag(pos_args[0].get('expected', False))
        else:
            exp_flag = self._is_expected_flag(expected or kwargs.get('expected', False))
        if exp_flag:
            tipo = 'expected'
        categoria_raw = str(categoria_raw).lower().replace('-', '_').replace(' ', '_').strip()
        descrizione = str(descrizione).strip('"')

        valid_tipi = ['income', 'expense', 'expected', 'invested']
        if tipo not in valid_tipi:
            return f'🦔 Errore: tipo non valido "{tipo}"\n   Usa: income, expense, expected, o invested'

        try:
            if isinstance(importo_val, (int, float)):
                importo = float(importo_val)
                if importo <= 0:
                    raise ValueError("Importo deve essere un numero positivo (> 0)")
            else:
                import re
                importo_str = str(importo_val)
                importo_match = re.match(r"^(\d+\.?\d*)", importo_str.replace(',', '.'))
                importo_val_clean = importo_match.group(1) if importo_match else importo_str
                validate_amount(importo_val_clean)
                importo = float(importo_val_clean)
        except ValueError as e:
            return f'🦔 Errore: {e}'

        try:
            validate_category(categoria_raw, tipo, self.categories)
        except ValueError as e:
            return f'🦔 Errore: {e}'

        header, transactions = self._load_transactions()

        max_id = max((t['id'] for t in transactions if isinstance(t.get('id'), int)), default=0)
        new_id = max_id + 1

        try:
            from .lib import normalize_date
        except ImportError:
            from lib import normalize_date

        normalized_date = normalize_date(data_str)
        if not normalized_date:
            return f'🦔 Errore: formato data non valido. Usa YYYY-MM-DD o GG/MM/AAAA'

        transactions.append({
            'id': new_id,
            'data': normalized_date,
            'tipo': tipo,
            'categoria': categoria_raw,
            'importo': importo,
            'descrizione': descrizione
        })

        transactions.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        lines = [
            '✅ Transazione aggiunta con successo!',
            f'📝 ID: {new_id}',
            f'📅 Data: {normalized_date}',
            f'💰 Tipo: {tipo.upper()}',
            f'🏷️ Categoria: {categoria_raw}',
            f'💸 Importo: €{importo:.2f}'
        ]
        if descrizione:
            lines.append(f'📝 Descrizione: "{descrizione}"')

        current_balance = self._get_cash_balance(transactions)
        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')

        return '\n'.join(lines)

    async def cmd_categories(self, *args, **kwargs) -> str:
        """List all categories."""
        cats = self.categories.get('categories', self.categories)
        lines = ['🦔 Categorie Disponibili:\n']

        if cats.get('income') and len(cats['income']) > 0:
            lines.append('💰 ENTRATE (income):')
            for cat in cats['income']:
                lines.append(f'   • {cat}')
            lines.append('')

        if cats.get('expense') and len(cats['expense']) > 0:
            lines.append('💸 USCITE (expense):')
            for cat in cats['expense']:
                lines.append(f'   • {cat}')
            lines.append('')

        if cats.get('invested') and len(cats['invested']) > 0:
            lines.append('📈 INVESTIMENTI (invested):')
            for cat in cats['invested']:
                lines.append(f'   • {cat}')
            lines.append('')

        all_expected = list(cats.get('income', [])) + list(cats.get('expense', []))
        if len(all_expected) > 0:
            lines.append('⏳ PREVISTE (expected):')
            lines.append('   [Condivide tutte le categorie income e expense]')

        return '\n'.join(lines)

    async def cmd_add_category(
        self,
        *pos_args,
        type: Optional[str] = None,
        category: Optional[str] = None,
        **kwargs
    ) -> str:
        """Add a new category."""
        tipo_raw = None
        cat_raw = None

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                tipo_raw = first.get('type') or first.get('tipo')
                cat_raw = first.get('category') or first.get('categoria')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) < 2:
                    return '🦔 Usage: /add-category <income/expense/invested> <categoria>'
                tipo_raw = str(raw_list[0])
                cat_raw = str(raw_list[1])
            else:
                raw_list = list(pos_args)
                if len(raw_list) < 2:
                    return '🦔 Usage: /add-category <income/expense/invested> <categoria>'
                tipo_raw = str(raw_list[0])
                cat_raw = str(raw_list[1])
        else:
            tipo_raw = type or kwargs.get('tipo')
            cat_raw = category or kwargs.get('categoria')

        if not tipo_raw or not cat_raw:
            return '🦔 Usage: /add-category <income/expense/invested> <categoria>'

        tipo = str(tipo_raw).lower().strip()
        orig_cat = str(cat_raw).strip()
        categoria = orig_cat.lower().replace('-', '_').replace(' ', '_')

        if tipo not in ['income', 'expense', 'invested']:
            return f'🦔 Errore: tipo "{tipo}" non valido\n   Usa: income, expense o invested'

        if not categoria or categoria.strip() == '':
            return '🦔 Errore: categoria non può essere vuota!'

        # Check existing
        existing_type = None
        for t, cats in self.categories.get('categories', {}).items():
            if any(c == categoria for c in cats):
                existing_type = t
                break

        if existing_type:
            if existing_type == tipo:
                return f'🦔 Errore: categoria "{orig_cat}" esiste già nel tipo {tipo}!'
            else:
                return f'🦔 Errore: categoria "{orig_cat}" esiste già nel tipo {existing_type}!\n   Non puoi avere la stessa categoria per tipi diversi.'

        if 'categories' not in self.categories:
            self.categories['categories'] = {}
        if tipo not in self.categories['categories']:
            self.categories['categories'][tipo] = []

        self.categories['categories'][tipo].append(categoria)
        self.categories['categories'][tipo] = sorted(self.categories['categories'][tipo])
        self._save_categories()

        lines = [
            '✅ Categoria aggiunta con successo!',
            f'🏷️ Tipo: {tipo.upper()}',
            f'📝 Nuova categoria: "{orig_cat}" (salvata come "{categoria}")',
            '',
            f'🔹 Categorie attuali per tipo {tipo}:'
        ]
        for cat in self.categories['categories'][tipo]:
            lines.append(f'   • {cat}')

        if tipo in ['income', 'expense']:
            lines.append('')
            lines.append('⏳ Nota: Questa categoria sarà anche disponibile per transazioni "expected" (previste)!')

        return '\n'.join(lines)

    async def cmd_confirm(
        self,
        *pos_args,
        id: Optional[Union[int, str]] = None,
        date: Optional[str] = None,
        amount: Optional[Union[float, int, str]] = None,
        description: Optional[str] = None,
        **kwargs
    ) -> str:
        """Confirm an expected transaction."""
        tx_id_raw = None
        new_date_str = None
        new_importo_val = None
        new_desc_str = None

        skip_vals = ["{}", "-", "", None]

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                tx_id_raw = first.get('id')
                new_date_str = first.get('date') or first.get('data')
                new_importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                new_desc_str = first.get('description') if 'description' in first else first.get('descrizione')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) < 1:
                    return '🦔 Usage: /confirm <ID> [data] [importo] [descrizione]'
                tx_id_raw = raw_list[0]
                new_date_str = raw_list[1] if len(raw_list) > 1 and raw_list[1] not in skip_vals else None
                new_importo_val = raw_list[2] if len(raw_list) > 2 and raw_list[2] not in skip_vals else None
                new_desc_str = raw_list[3] if len(raw_list) > 3 and raw_list[3] not in skip_vals else None
            else:
                raw_list = list(pos_args)
                if len(raw_list) < 1:
                    return '🦔 Usage: /confirm <ID> [data] [importo] [descrizione]'
                tx_id_raw = raw_list[0]
                new_date_str = raw_list[1] if len(raw_list) > 1 and raw_list[1] not in skip_vals else None
                new_importo_val = raw_list[2] if len(raw_list) > 2 and raw_list[2] not in skip_vals else None
                new_desc_str = raw_list[3] if len(raw_list) > 3 and raw_list[3] not in skip_vals else None
        else:
            tx_id_raw = id or kwargs.get('id')
            new_date_str = date or kwargs.get('data')
            new_importo_val = amount if amount is not None else kwargs.get('importo')
            new_desc_str = description if description is not None else kwargs.get('descrizione')

        if tx_id_raw is None:
            return '🦔 Usage: /confirm <ID> [data] [importo] [descrizione]'

        if new_date_str in skip_vals:
            new_date_str = None
        if new_importo_val in skip_vals:
            new_importo_val = None
        if new_desc_str in skip_vals:
            new_desc_str = None

        try:
            tx_id = int(tx_id_raw)
            if tx_id <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return '🦔 Errore: ID deve essere un numero intero positivo (> 0)'

        try:
            from .lib import normalize_date, validate_amount
        except ImportError:
            from lib import normalize_date, validate_amount

        nuova_data = None
        if new_date_str:
            nuova_data = normalize_date(str(new_date_str))
            if not nuova_data:
                return f'🦔 Errore: data invalida "{new_date_str}"'

        nuovo_importo = None
        if new_importo_val is not None:
            try:
                if isinstance(new_importo_val, (int, float)):
                    nuovo_importo = float(new_importo_val)
                    if nuovo_importo <= 0:
                        raise ValueError("Importo deve essere un numero positivo (> 0)")
                else:
                    validate_amount(str(new_importo_val))
                    nuovo_importo = float(str(new_importo_val))
            except ValueError as e:
                return f'🦔 Errore: {e}'

        header, transactions = self._load_transactions()
        if not transactions:
            return '🦔 Errore: il file CSV è vuoto!'

        tx_index = -1
        for i, t in enumerate(transactions):
            if isinstance(t.get('id'), int) and t['id'] == tx_id:
                tx_index = i
                break

        if tx_index == -1:
            return f'🦔 Errore: transazione con ID {tx_id} non trovata nel CSV!'

        tx = transactions[tx_index]
        if tx['tipo'] != 'expected':
            return f'🦔 Errore: la transazione con ID {tx_id} non è di tipo "expected" (prevista)!'

        eff_type = get_effective_type(tx['categoria'], self.categories)
        if not eff_type:
            return f'🦔 Errore: la categoria "{tx["categoria"]}" non può essere una transazione expected!'

        final_date = nuova_data or tx['data']
        final_importo = nuovo_importo if nuovo_importo is not None else tx['importo']

        tx['tipo'] = eff_type
        tx['data'] = final_date
        tx['importo'] = final_importo

        if new_desc_str is not None:
            tx['descrizione'] = str(new_desc_str)

        transactions.sort(key=lambda t: (normalize_date(t.get('data', '')) or '0000-00-00', t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        lines = [
            '✅ Transazione convertita con successo!',
            f'📝 ID: {tx_id}',
            f'📅 Data: {final_date}',
            f'💰 Tipo precedente: "expected" (prevista)',
            f'💰 Tipo attuale: "{eff_type.upper()}" ({tx["categoria"]})',
            f'💸 Importo: €{tx["importo"]:.2f}'
        ]
        if tx.get('descrizione'):
            lines.append(f'📝 Descrizione: "{tx["descrizione"]}"')

        type_names = {'income': 'Entrata', 'expense': 'Uscita'}
        lines.append('')
        lines.append(f'{type_names.get(eff_type, eff_type)} "{tx["categoria"]}" registrata come effettiva!')

        current_balance = self._get_cash_balance(transactions)
        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')

        return '\n'.join(lines)

    async def cmd_edit(
        self,
        *pos_args,
        id: Optional[Union[int, str]] = None,
        date: Optional[str] = None,
        category: Optional[str] = None,
        amount: Optional[Union[float, int, str]] = None,
        description: Optional[str] = None,
        type: Optional[str] = None,
        **kwargs
    ) -> str:
        """Edit an existing transaction."""
        tx_id_raw = None
        new_date_str = None
        new_cat_str = None
        new_importo_val = None
        new_desc_str = None
        new_type_str = None

        skip_vals = ["{}", "-", "", None]

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                tx_id_raw = first.get('id')
                new_date_str = first.get('date') or first.get('data')
                new_cat_str = first.get('category') or first.get('categoria')
                new_importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                new_desc_str = first.get('description') if 'description' in first else first.get('descrizione')
                new_type_str = first.get('type') or first.get('tipo')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) < 1:
                    return '🦔 Usage: /edit <ID> [data] [category] [importo] [descrizione]'
                tx_id_raw = raw_list[0]
                new_date_str = raw_list[1] if len(raw_list) > 1 and raw_list[1] not in skip_vals else None
                new_cat_str = raw_list[2] if len(raw_list) > 2 and raw_list[2] not in skip_vals else None
                new_importo_val = raw_list[3] if len(raw_list) > 3 and raw_list[3] not in skip_vals else None
                new_desc_str = ' '.join(str(x) for x in raw_list[4:]).strip('"') if len(raw_list) > 4 and raw_list[4] not in skip_vals else None
            else:
                raw_list = list(pos_args)
                if len(raw_list) < 1:
                    return '🦔 Usage: /edit <ID> [data] [category] [importo] [descrizione]'
                tx_id_raw = raw_list[0]
                new_date_str = raw_list[1] if len(raw_list) > 1 and raw_list[1] not in skip_vals else None
                new_cat_str = raw_list[2] if len(raw_list) > 2 and raw_list[2] not in skip_vals else None
                new_importo_val = raw_list[3] if len(raw_list) > 3 and raw_list[3] not in skip_vals else None
                new_desc_str = ' '.join(str(x) for x in raw_list[4:]).strip('"') if len(raw_list) > 4 and raw_list[4] not in skip_vals else None
        else:
            tx_id_raw = id or kwargs.get('id')
            new_date_str = date or kwargs.get('data')
            new_cat_str = category or kwargs.get('categoria')
            new_importo_val = amount if amount is not None else kwargs.get('importo')
            new_desc_str = description if description is not None else kwargs.get('descrizione')
            new_type_str = type or kwargs.get('type') or kwargs.get('tipo')

        if tx_id_raw is None:
            return '🦔 Usage: /edit <ID> [data] [category] [importo] [descrizione]'

        if new_date_str in skip_vals:
            new_date_str = None
        if new_cat_str in skip_vals:
            new_cat_str = None
        if new_importo_val in skip_vals:
            new_importo_val = None
        if new_desc_str in skip_vals:
            new_desc_str = None

        try:
            tx_id = int(tx_id_raw)
            if tx_id <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return '🦔 Errore: ID deve essere un numero intero positivo (> 0)'

        try:
            from .lib import normalize_date, validate_amount
        except ImportError:
            from lib import normalize_date, validate_amount

        nuova_data = None
        if new_date_str:
            nuova_data = normalize_date(str(new_date_str))
            if not nuova_data:
                return f'🦔 Errore: data invalida "{new_date_str}"'

        nuovo_importo = None
        if new_importo_val is not None:
            try:
                if isinstance(new_importo_val, (int, float)):
                    nuovo_importo = float(new_importo_val)
                    if nuovo_importo <= 0:
                        raise ValueError("Importo deve essere un numero positivo (> 0)")
                else:
                    validate_amount(str(new_importo_val))
                    nuovo_importo = float(str(new_importo_val))
            except ValueError as e:
                return f'🦔 Errore: {e}'

        header, transactions = self._load_transactions()
        if not transactions:
            return '🦔 Errore: il file CSV è vuoto!'

        tx_index = -1
        for i, t in enumerate(transactions):
            if isinstance(t.get('id'), int) and t['id'] == tx_id:
                tx_index = i
                break

        if tx_index == -1:
            return f'🦔 Errore: transazione con ID {tx_id} non trovata nel CSV!\n   Verifica che l\'ID sia corretto o usa /last per vedere le transazioni disponibili'

        tx = transactions[tx_index]

        nuovo_tipo = None
        if new_type_str and new_type_str not in skip_vals:
            cand = str(new_type_str).lower().strip()
            if cand not in ('income', 'expense', 'expected', 'invested'):
                return f'🦔 Errore: tipo non valido "{new_type_str}". Usa: income, expense, expected, o invested'
            nuovo_tipo = cand

        final_tipo = nuovo_tipo or tx['tipo']

        nuova_categoria = None
        if new_cat_str:
            try:
                from .lib import normalize_category, validate_category
            except ImportError:
                from lib import normalize_category, validate_category

            try:
                validate_category(str(new_cat_str), final_tipo, self.categories)
                nuova_categoria = normalize_category(str(new_cat_str))
            except ValueError as e:
                return f'🦔 Errore: {e}'
        elif nuovo_tipo and nuovo_tipo != tx['tipo']:
            try:
                from .lib import validate_category
            except ImportError:
                from lib import validate_category
            try:
                validate_category(str(tx['categoria']), final_tipo, self.categories)
            except ValueError as e:
                return f'🦔 Errore: la categoria attuale "{tx["categoria"]}" non è valida per il nuovo tipo "{final_tipo}": {e}'

        final_date = nuova_data or tx['data']
        final_importo = nuovo_importo if nuovo_importo is not None else tx['importo']
        final_categoria = nuova_categoria or tx['categoria']

        tx['tipo'] = final_tipo
        tx['data'] = final_date
        tx['importo'] = final_importo
        tx['categoria'] = final_categoria

        if new_desc_str is not None:
            tx['descrizione'] = str(new_desc_str)

        transactions.sort(key=lambda t: (normalize_date(t.get('data', '')) or '0000-00-00', t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        lines = [
            '✅ Transazione modificata con successo!',
            f'📝 ID: {tx_id}',
            f'📅 Data: {final_date}',
            f'💰 Tipo: "{tx["tipo"].upper()}" ({tx["categoria"]})',
            f'💸 Importo: €{tx["importo"]:.2f}'
        ]
        if tx.get('descrizione'):
            lines.append(f'📝 Descrizione: "{tx["descrizione"]}"')

        return '\n'.join(lines)

    async def cmd_last(
        self,
        *pos_args,
        limit: Optional[Union[int, str]] = None,
        type: Optional[str] = None,
        **kwargs
    ) -> str:
        """Show last N transactions."""
        n = 10
        filter_type = None

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                n_raw = first.get('limit') if 'limit' in first else first.get('n', 10)
                filter_type = first.get('type')
                try:
                    n = int(n_raw)
                except (ValueError, TypeError):
                    n = 10
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if raw_list:
                    if not str(raw_list[0]).isdigit():
                        lines = [
                            '🦔 Usage: /last <N> [income|expense|expected|invested]',
                            '   N: numero di transazioni da mostrare',
                            '   tipo-filtro (opzionale): income, expense, expected, invested'
                        ]
                        return '\n'.join(lines)
                    n = int(raw_list[0])
                    if len(raw_list) > 1:
                        filter_type = str(raw_list[1]).lower()
            else:
                raw_list = list(pos_args)
                if raw_list:
                    if not str(raw_list[0]).isdigit():
                        lines = [
                            '🦔 Usage: /last <N> [income|expense|expected|invested]',
                            '   N: numero di transazioni da mostrare',
                            '   tipo-filtro (opzionale): income, expense, expected, invested'
                        ]
                        return '\n'.join(lines)
                    n = int(raw_list[0])
                    if len(raw_list) > 1:
                        filter_type = str(raw_list[1]).lower()
        else:
            if limit is not None:
                try:
                    n = int(limit)
                except (ValueError, TypeError):
                    n = 10
            elif 'n' in kwargs:
                try:
                    n = int(kwargs['n'])
                except (ValueError, TypeError):
                    n = 10
            filter_type = type or kwargs.get('filter_type')

        if filter_type:
            filter_type = str(filter_type).lower().strip()
            if filter_type not in ['income', 'expense', 'expected', 'invested']:
                return f'🦔 Errore: tipo non valido "{filter_type}"\n   Usa: income, expense, expected, o invested'

        header, transactions = self._load_transactions()
        if not transactions:
            return '🦔 Nessun dato nel CSV'

        if filter_type:
            transactions = [t for t in transactions if t['tipo'] == filter_type]

        transactions.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        if n == 0:
            today = datetime.now()
            first_day = f'{today.year}-{str(today.month).zfill(2)}-01'
            last_n = [t for t in transactions if t['data'] >= first_day]
        else:
            last_n = transactions[-n:] if len(transactions) >= n else transactions

        if not last_n:
            ret = '🦔 Nessuna transazione trovata'
            if filter_type:
                ret += f'\n   (filtro: {filter_type})'
            return ret

        lines = [f'# 🦔 ULTIME {len(last_n)} TRANSAZIONI']
        if n == 0:
            lines.append('## 📊 PERIODO: ULTIMO MESE')
        elif filter_type:
            lines.append(f'## 📊 FILTRO: {filter_type.upper()}')

        summary = {'income': 0, 'expense': 0, 'invested': 0}
        expected_income = 0
        expected_expense = 0

        for tx in last_n:
            val = float(tx['importo'])

            if tx['tipo'] == 'income': summary['income'] += val
            elif tx['tipo'] == 'expense': summary['expense'] += val
            elif tx['tipo'] == 'invested': summary['invested'] += val

            sign = ''
            emoji = '•'

            if tx['tipo'] == 'expected':
                eff_type = get_effective_type(tx['categoria'], self.categories)
                sign = '+' if eff_type == 'income' else '-'
                emoji = '📅'
                if eff_type == 'income':
                    expected_income += val
                elif eff_type == 'expense':
                    expected_expense += val
            else:
                if tx['tipo'] == 'income': sign, emoji = '+', '💰'
                elif tx['tipo'] == 'expense': sign, emoji = '-', '💸'
                elif tx['tipo'] == 'invested': sign, emoji = '→', '📈'

            desc_part = f'  "{tx["descrizione"]}"' if tx.get('descrizione') else ''
            lines.append(f'- [{tx["id"]}]  {tx["data"]}  {emoji}  {format_category(tx["categoria"])}  {sign}{val:.2f}€{desc_part}')

        expected_net = expected_income - expected_expense

        lines.append('\n## 📊 RIEPILOGO:')
        if summary['income'] > 0: lines.append(f"- 💰 Entrate: +{summary['income']:.2f}€")
        if summary['expense'] > 0: lines.append(f"- 💸 Uscite: -{summary['expense']:.2f}€")
        if expected_net != 0:
            sign = '+' if expected_net >= 0 else ''
            lines.append(f"- 📅 Previste: {sign}{expected_net:.2f}€")
        if summary['invested'] > 0: lines.append(f"- 📈 Investimenti: -{summary['invested']:.2f}€")

        netto_reale = summary['income'] - summary['expense'] - summary['invested']
        proiezione_netto = netto_reale + expected_income - expected_expense

        lines.append(f'### ✅ NETTO: {"+" if netto_reale >= 0 else ""}{netto_reale:.2f}€')
        lines.append(f'### 🔮 PROIEZIONE (con previste): {"+" if proiezione_netto >= 0 else ""}{proiezione_netto:.2f}€')

        return '\n'.join(lines)

    async def cmd_remove(
        self,
        *pos_args,
        id: Optional[Union[int, str]] = None,
        **kwargs
    ) -> str:
        """Remove a transaction."""
        tx_id_raw = None

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                tx_id_raw = first.get('id')
            elif isinstance(first, (list, tuple)):
                if len(first) > 0:
                    tx_id_raw = first[0]
            else:
                tx_id_raw = pos_args[0]
        else:
            tx_id_raw = id or kwargs.get('id')

        if tx_id_raw is None:
            return '🦔 Usage: /remove <ID>\n\n   ID: numero intero > 0 della transazione da rimuovere\n\nEsempi:\n   /remove 219  → Rimuove la transazione con ID 219'

        try:
            tx_id = int(tx_id_raw)
            if tx_id <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return '🦔 Errore: ID deve essere un numero intero positivo (> 0)'

        header, transactions = self._load_transactions()
        if not transactions:
            return '🦔 Errore: il file CSV è vuoto!'

        tx_found = None
        filtered = []
        for t in transactions:
            if isinstance(t.get('id'), int) and t['id'] == tx_id:
                tx_found = t
            else:
                filtered.append(t)

        if not tx_found:
            return f"🦔 Errore: transazione con ID {tx_id} non trovata nel CSV!\n   Verifica che l'ID sia corretto o usa /last per vedere le transazioni disponibili"

        filtered.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, filtered)
        except IOError as e:
            return f'🦔 Errore: {e}'

        current_balance = self._get_cash_balance(filtered)
        lines = [
            '✅ Transazione rimossa con successo!',
            f'📝 ID rimosso: {tx_id}',
            f'📅 Data: {tx_found["data"]}',
            f'💰 Tipo: {tx_found["tipo"].upper()}',
            f'🏷️ Categoria: {tx_found["categoria"]}',
            f'💸 Importo: €{tx_found["importo"]:.2f}',
            '',
            f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}'
        ]
        return '\n'.join(lines)

    async def cmd_update_portfolio(
        self,
        *pos_args,
        platform: Optional[str] = None,
        value: Optional[Union[float, int, str]] = None,
        description: Optional[str] = None,
        note: Optional[str] = None,
        moneyfarm_value: Optional[Union[float, int, str]] = None,
        **kwargs
    ) -> str:
        """Update investment market value."""
        platform_raw = None
        val_str1 = None
        val_str2 = None
        new_note_in = None

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                platform_raw = first.get('platform')
                val_str1 = first.get('value')
                val_str2 = first.get('moneyfarm_value')
                new_note_in = first.get('description') or first.get('note')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) < 2:
                    lines = [
                        '🦔 Update Portfolio Values\n',
                        'Uso: /update-portfolio <platform> <value> [note]\n',
                        'Piattaforme:',
                        '  bitpanda   → aggiorna solo Bitpanda',
                        '  moneyfarm  → aggiorna solo Moneyfarm',
                        '  all        → aggiorna entrambe (serve un secondo valore)\n',
                        'Esempio: /update-portfolio bitpanda 2800 "Aggiornato manualmente"'
                    ]
                    return '\n'.join(lines)
                platform_raw = raw_list[0]
                val_str1 = raw_list[1]
                if platform_raw == 'all':
                    val_str2 = raw_list[2] if len(raw_list) > 2 else None
                    new_note_in = ' '.join(str(x) for x in raw_list[3:]) if len(raw_list) > 3 else None
                else:
                    new_note_in = ' '.join(str(x) for x in raw_list[2:]) if len(raw_list) > 2 else None
            else:
                raw_list = list(pos_args)
                if len(raw_list) < 2:
                    lines = [
                        '🦔 Update Portfolio Values\n',
                        'Uso: /update-portfolio <platform> <value> [note]\n',
                        'Piattaforme:',
                        '  bitpanda   → aggiorna solo Bitpanda',
                        '  moneyfarm  → aggiorna solo Moneyfarm',
                        '  all        → aggiorna entrambe (serve un secondo valore)\n',
                        'Esempio: /update-portfolio bitpanda 2800 "Aggiornato manualmente"'
                    ]
                    return '\n'.join(lines)
                platform_raw = raw_list[0]
                val_str1 = raw_list[1]
                if platform_raw == 'all':
                    val_str2 = raw_list[2] if len(raw_list) > 2 else None
                    new_note_in = ' '.join(str(x) for x in raw_list[3:]) if len(raw_list) > 3 else None
                else:
                    new_note_in = ' '.join(str(x) for x in raw_list[2:]) if len(raw_list) > 2 else None
        else:
            platform_raw = platform or kwargs.get('platform')
            val_str1 = value if value is not None else kwargs.get('value')
            val_str2 = moneyfarm_value if moneyfarm_value is not None else kwargs.get('moneyfarm_value')
            new_note_in = description or note or kwargs.get('description') or kwargs.get('note')

        if not platform_raw or val_str1 is None:
            lines = [
                '🦔 Update Portfolio Values\n',
                'Uso: /update-portfolio <platform> <value> [note]\n',
                'Piattaforme:',
                '  bitpanda   → aggiorna solo Bitpanda',
                '  moneyfarm  → aggiorna solo Moneyfarm',
                '  all        → aggiorna entrambe (serve un secondo valore)\n',
                'Esempio: /update-portfolio bitpanda 2800 "Aggiornato manualmente"'
            ]
            return '\n'.join(lines)

        platform = str(platform_raw).lower().strip()

        state = self._load_state()
        if 'resoconti' not in state: state['resoconti'] = {}
        if not isinstance(state['resoconti'].get('saldo_bitpanda_attuale'), list):
            state['resoconti']['saldo_bitpanda_attuale'] = []
        if not isinstance(state['resoconti'].get('saldo_moneyfarm_attuale'), list):
            state['resoconti']['saldo_moneyfarm_attuale'] = []

        today = datetime.now()
        date_str = f"{str(today.day).zfill(2)}/{str(today.month).zfill(2)}/{today.year}"
        new_note = str(new_note_in) if new_note_in else f'Aggiornato manualmente il {date_str}'

        updated = []

        if platform in ['bitpanda', 'all']:
            bp_str = str(val_str1)
            try:
                new_value = float(bp_str.replace(',', '.'))
            except ValueError:
                return '🦔 Errore: valore non valido per Bitpanda.'

            state['resoconti']['saldo_bitpanda_attuale'].append({'value': new_value, 'note': new_note})
            if platform == 'bitpanda': updated.append('Bitpanda')

        if platform in ['moneyfarm', 'all']:
            if platform == 'all':
                if val_str2 is None:
                    return '🦔 Errore: con "all" serve il valore per entrambe le piattaforme.\n   Uso: /update-portfolio all <bitpanda_value> <moneyfarm_value>'
                mf_str = str(val_str2)
            else:
                mf_str = str(val_str1)

            try:
                mf_value = float(mf_str.replace(',', '.'))
            except ValueError:
                return '🦔 Errore: valore non valido per Moneyfarm.'

            state['resoconti']['saldo_moneyfarm_attuale'].append({'value': mf_value, 'note': new_note})
            if platform == 'moneyfarm': updated.append('Moneyfarm')

        if platform == 'all':
            updated.extend(['Bitpanda', 'Moneyfarm'])

        state_path = self.data_paths['state']
        state_path.parent.mkdir(parents=True, exist_ok=True)
        if state_path.exists():
            try:
                bak_path = state_path.with_name(f"{state_path.name}.bak")
                bak_path.write_bytes(state_path.read_bytes())
            except Exception as e:
                logger.debug("Failed creating state.json.bak: %s", e)
        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding='utf-8')

        lines = ['🦔 PORTFOLIO AGGIORNATO\n']
        if 'Bitpanda' in updated:
            val = state['resoconti']['saldo_bitpanda_attuale'][-1]['value']
            lines.append(f'💹 Bitpanda: {val}€')
        if 'Moneyfarm' in updated:
            val = state['resoconti']['saldo_moneyfarm_attuale'][-1]['value']
            lines.append(f'🏦 Moneyfarm: {val}€')

        lines.append('\n✅ Valori aggiornati in state.json (cronologia conservata)\n')
        return '\n'.join(lines)


    async def cmd_entrata(
        self,
        *pos_args,
        amount: Optional[Union[float, int, str]] = None,
        category: Optional[str] = None,
        date: Optional[str] = None,
        description: str = "",
        expected: bool = False,
        **kwargs
    ) -> str:
        """Registra un'entrata contabile (income o expected)."""
        importo_val = None
        cat_val = None
        date_val = None
        desc_val = ""
        exp_flag = False

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                cat_val = first.get('category') or first.get('categoria')
                date_val = first.get('date') or first.get('data')
                desc_val = first.get('description') or first.get('descrizione', '')
                exp_flag = self._is_expected_flag(first.get('expected', False))
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
            else:
                raw_list = list(pos_args)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
        else:
            importo_val = amount if amount is not None else kwargs.get('importo')
            cat_val = category or kwargs.get('categoria')
            date_val = date or kwargs.get('data')
            desc_val = description or kwargs.get('descrizione', '')
            exp_flag = self._is_expected_flag(expected or kwargs.get('expected', False))

        if importo_val is None or cat_val is None:
            return '🦔 Usage: /entrata <importo> <categoria> [data] [descrizione]'

        try:
            validate_amount(importo_val)
            importo = float(str(importo_val).replace(',', '.'))
        except ValueError as e:
            return f'🦔 Errore: {e}'

        categoria_raw = str(cat_val).lower().replace('-', '_').replace(' ', '_').strip()
        try:
            validate_category(categoria_raw, 'income', self.categories)
        except ValueError as e:
            return f'🦔 Errore: {e}'

        if not date_val:
            normalized_date = datetime.now().strftime('%Y-%m-%d')
        else:
            normalized_date = normalize_date(str(date_val))
            if not normalized_date:
                return '🦔 Errore: formato data non valido. Usa YYYY-MM-DD o GG/MM/AAAA'

        tipo = 'expected' if exp_flag else 'income'
        descrizione = str(desc_val).strip('"')

        header, transactions = self._load_transactions()
        max_id = max((t['id'] for t in transactions if isinstance(t.get('id'), int)), default=0)
        new_id = max_id + 1

        transactions.append({
            'id': new_id,
            'data': normalized_date,
            'tipo': tipo,
            'categoria': categoria_raw,
            'importo': importo,
            'descrizione': descrizione
        })
        transactions.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        current_balance = self._get_cash_balance(transactions)
        status_label = " (PREVISTA)" if exp_flag else ""
        lines = [
            f'✅ Entrata{status_label} registrata con successo!',
            f'📝 ID: {new_id}',
            f'📅 Data: {normalized_date}',
            f'💰 Tipo: {tipo.upper()}',
            f'🏷️ Categoria: {categoria_raw}',
            f'💸 Importo: €{importo:.2f}'
        ]
        if descrizione:
            lines.append(f'📝 Descrizione: "{descrizione}"')

        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')
        return '\n'.join(lines)

    async def cmd_uscita(
        self,
        *pos_args,
        amount: Optional[Union[float, int, str]] = None,
        category: Optional[str] = None,
        date: Optional[str] = None,
        description: str = "",
        expected: bool = False,
        **kwargs
    ) -> str:
        """Registra un'uscita contabile (expense o expected)."""
        importo_val = None
        cat_val = None
        date_val = None
        desc_val = ""
        exp_flag = False

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                cat_val = first.get('category') or first.get('categoria')
                date_val = first.get('date') or first.get('data')
                desc_val = first.get('description') or first.get('descrizione', '')
                exp_flag = self._is_expected_flag(first.get('expected', False))
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
            else:
                raw_list = list(pos_args)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
        else:
            importo_val = amount if amount is not None else kwargs.get('importo')
            cat_val = category or kwargs.get('categoria')
            date_val = date or kwargs.get('data')
            desc_val = description or kwargs.get('descrizione', '')
            exp_flag = self._is_expected_flag(expected or kwargs.get('expected', False))

        if importo_val is None or cat_val is None:
            return '🦔 Usage: /uscita <importo> <categoria> [data] [descrizione]'

        try:
            validate_amount(importo_val)
            importo = float(str(importo_val).replace(',', '.'))
        except ValueError as e:
            return f'🦔 Errore: {e}'

        categoria_raw = str(cat_val).lower().replace('-', '_').replace(' ', '_').strip()
        try:
            validate_category(categoria_raw, 'expense', self.categories)
        except ValueError as e:
            return f'🦔 Errore: {e}'

        if not date_val:
            normalized_date = datetime.now().strftime('%Y-%m-%d')
        else:
            normalized_date = normalize_date(str(date_val))
            if not normalized_date:
                return '🦔 Errore: formato data non valido. Usa YYYY-MM-DD o GG/MM/AAAA'

        tipo = 'expected' if exp_flag else 'expense'
        descrizione = str(desc_val).strip('"')

        header, transactions = self._load_transactions()
        max_id = max((t['id'] for t in transactions if isinstance(t.get('id'), int)), default=0)
        new_id = max_id + 1

        transactions.append({
            'id': new_id,
            'data': normalized_date,
            'tipo': tipo,
            'categoria': categoria_raw,
            'importo': importo,
            'descrizione': descrizione
        })
        transactions.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        current_balance = self._get_cash_balance(transactions)
        status_label = " (PREVISTA)" if exp_flag else ""
        lines = [
            f'✅ Uscita{status_label} registrata con successo!',
            f'📝 ID: {new_id}',
            f'📅 Data: {normalized_date}',
            f'💰 Tipo: {tipo.upper()}',
            f'🏷️ Categoria: {categoria_raw}',
            f'💸 Importo: €{importo:.2f}'
        ]
        if descrizione:
            lines.append(f'📝 Descrizione: "{descrizione}"')

        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')
        return '\n'.join(lines)

    async def cmd_investimento(
        self,
        *pos_args,
        amount: Optional[Union[float, int, str]] = None,
        category: Optional[str] = None,
        platform: Optional[str] = None,
        date: Optional[str] = None,
        description: str = "",
        **kwargs
    ) -> str:
        """Registra un investimento verso una piattaforma abilitata."""
        importo_val = None
        cat_val = None
        date_val = None
        desc_val = ""

        if pos_args:
            first = pos_args[0]
            if isinstance(first, dict):
                importo_val = first.get('amount') if 'amount' in first else first.get('importo')
                cat_val = first.get('category') or first.get('categoria') or first.get('platform') or first.get('piattaforma')
                date_val = first.get('date') or first.get('data')
                desc_val = first.get('description') or first.get('descrizione', '')
            elif isinstance(first, (list, tuple)):
                raw_list = list(first)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
            else:
                raw_list = list(pos_args)
                if len(raw_list) >= 1:
                    importo_val = raw_list[0]
                if len(raw_list) >= 2:
                    cat_val = raw_list[1]
                if len(raw_list) >= 3:
                    cand_date = normalize_date(str(raw_list[2]))
                    if cand_date:
                        date_val = cand_date
                        desc_val = ' '.join(str(x) for x in raw_list[3:]).strip('"')
                    else:
                        desc_val = ' '.join(str(x) for x in raw_list[2:]).strip('"')
        else:
            importo_val = amount if amount is not None else kwargs.get('importo')
            cat_val = category or platform or kwargs.get('categoria') or kwargs.get('piattaforma')
            date_val = date or kwargs.get('data')
            desc_val = description or kwargs.get('descrizione', '')

        if importo_val is None or cat_val is None:
            return '🦔 Usage: /investimento <importo> <piattaforma> [data] [descrizione]'

        try:
            validate_amount(importo_val)
            importo = float(str(importo_val).replace(',', '.'))
        except ValueError as e:
            return f'🦔 Errore: {e}'

        categoria_raw = str(cat_val).lower().replace('-', '_').replace(' ', '_').strip()
        try:
            validate_category(categoria_raw, 'invested', self.categories)
        except ValueError as e:
            return f'🦔 Errore: {e}'

        if not date_val:
            normalized_date = datetime.now().strftime('%Y-%m-%d')
        else:
            normalized_date = normalize_date(str(date_val))
            if not normalized_date:
                return '🦔 Errore: formato data non valido. Usa YYYY-MM-DD o GG/MM/AAAA'

        descrizione = str(desc_val).strip('"')

        header, transactions = self._load_transactions()
        max_id = max((t['id'] for t in transactions if isinstance(t.get('id'), int)), default=0)
        new_id = max_id + 1

        transactions.append({
            'id': new_id,
            'data': normalized_date,
            'tipo': 'invested',
            'categoria': categoria_raw,
            'importo': importo,
            'descrizione': descrizione
        })
        transactions.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, transactions)
        except IOError as e:
            return f'🦔 Errore: {e}'

        current_balance = self._get_cash_balance(transactions)
        lines = [
            '✅ Investimento registrato con successo!',
            f'📝 ID: {new_id}',
            f'📅 Data: {normalized_date}',
            f'💰 Tipo: INVESTED',
            f'🏷️ Piattaforma: {categoria_raw}',
            f'💸 Importo: €{importo:.2f}'
        ]
        if descrizione:
            lines.append(f'📝 Descrizione: "{descrizione}"')

        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')
        return '\n'.join(lines)

    async def cmd_annulla(self, *args, **kwargs) -> str:
        """Annulla l'ultima transazione inserita in ordine di ID."""
        header, transactions = self._load_transactions()
        if not transactions:
            return '🦔 Nessuna transazione presente da annullare.'

        last_tx = max(transactions, key=lambda t: t.get('id', 0))
        remaining = [t for t in transactions if t.get('id') != last_tx.get('id')]
        remaining.sort(key=lambda t: (t.get('data', ''), t.get('id', 0)))

        try:
            write_transactions_csv(self.data_paths['csv'], header, remaining)
        except IOError as e:
            return f'🦔 Errore: {e}'

        current_balance = self._get_cash_balance(remaining)
        lines = [
            '✅ Ultima transazione annullata con successo!',
            f'📝 ID rimosso: {last_tx["id"]}',
            f'📅 Data: {last_tx["data"]}',
            f'💰 Tipo: {last_tx["tipo"].upper()}',
            f'🏷️ Categoria: {last_tx["categoria"]}',
            f'💸 Importo: €{last_tx["importo"]:.2f}'
        ]
        if last_tx.get('descrizione'):
            lines.append(f'📝 Descrizione: "{last_tx["descrizione"]}"')

        lines.append('')
        lines.append(f'💰 Saldo cassa attuale: {format_currency_eur(current_balance)}')
        return '\n'.join(lines)

    async def cmd_undo(self, *args, **kwargs) -> str:
        """Alias per cmd_annulla."""
        return await self.cmd_annulla(*args, **kwargs)

    async def get_help(self) -> str:
        """Get help text."""
        return await self.cmd_help()
