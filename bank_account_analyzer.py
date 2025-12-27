#!/usr/bin/env python3
"""
Bank Statement Analyzer - Desktop Application
A GUI application to analyze MSUFCU bank statement PDFs

Requirements:
    pip install pandas pdfplumber matplotlib tkinter

Usage:
    python bank_statement_app.py
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import pdfplumber
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import re
import json
import os
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from datetime import datetime
import threading


# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class Transaction:
    """Represents a single transaction"""
    post_date: str
    trans_date: Optional[str]
    amount: float
    balance: float
    description: str
    category: str = ""
    merchant: str = ""
    is_recurring: bool = False


@dataclass
class Account:
    """Represents a bank account"""
    name: str
    account_id: str
    account_type: str
    dividends_ytd: float = 0.0
    opening_balance: float = 0.0
    closing_balance: float = 0.0
    apy: Optional[float] = None
    transactions: List[Transaction] = field(default_factory=list)
    
    @property
    def net_change(self) -> float:
        return self.closing_balance - self.opening_balance


@dataclass
class BankStatement:
    """Represents a complete bank statement"""
    statement_period_start: str
    statement_period_end: str
    account_number: str
    customer_name: str
    customer_address: str
    bank_name: str = ""
    accounts: List[Account] = field(default_factory=list)
    year_to_date_dividends: float = 0.0
    
    @property
    def total_balance(self) -> float:
        return sum(a.closing_balance for a in self.accounts)
    
    def to_dataframe(self) -> pd.DataFrame:
        """Convert all transactions to DataFrame"""
        rows = []
        for account in self.accounts:
            for trans in account.transactions:
                if trans.amount != 0:
                    rows.append({
                        'Account': account.name,
                        'Date': trans.post_date,
                        'Amount': trans.amount,
                        'Balance': trans.balance,
                        'Category': trans.category,
                        'Merchant': trans.merchant,
                        'Description': trans.description[:50]
                    })
        return pd.DataFrame(rows)


# ============================================================================
# TRANSACTION CATEGORIZER
# ============================================================================

class TransactionCategorizer:
    """Categorizes transactions based on merchant patterns"""
    
    CATEGORY_PATTERNS = {
        'Rent/Housing': ['skyvue', 'rent', 'apartment', 'housing', 'mortgage'],
        'Groceries': ['kroger', 'meijer', 'walmart', 'target', 'aldi', 'costco', 'whole foods'],
        'Dining - Fast Food': ['subway', 'panda express', 'chipotle', 'qdoba', 'taco bell', 
                               'domino', 'mcdonalds', 'burger king', 'wendys'],
        'Dining - Restaurant': ['restaurant', 'harpers', 'curry house', 'cafe', 'grill', 'bistro'],
        'Transportation - Rideshare': ['uber', 'lyft', 'pending.uber'],
        'Transportation - Other': ['michigan flyer', 'amtrak', 'greyhound', 'bus', 'train'],
        'Transportation - Gas': ['shell', 'marathon', 'bp', 'speedway gas', 'mobil', 'exxon'],
        'Subscriptions': ['spotify', 'netflix', 'hulu', 'patreon', 'medium', 'claude.ai', 
                         'anthropic', 'disney+', 'hbo', 'youtube'],
        'Utilities - Phone': ['mint mobile', 'verizon', 'at&t', 't-mobile', 'sprint'],
        'Utilities - Internet': ['comcast', 'xfinity', 'spectrum'],
        'Health': ['medical', 'pharmacy', 'cvs', 'walgreens', 'trust medical', 'hospital'],
        'Shopping - Electronics': ['best buy', 'bestbuy', 'apple store', 'newegg'],
        'Shopping - Online': ['amazon', 'ebay', 'etsy'],
        'Shopping - Retail': ['target', 'walmart', 'kohls', 'macys'],
        'Convenience Store': ['conrads', '7-eleven', 'speedway', 'party store', 'oades'],
        'Entertainment': ['cinema', 'theater', 'concert', 'studio', 'movie'],
        'Education': ['university', 'college', 'tuition', 'bookstore'],
        'Fees': ['fee', 'service fee', 'international', 'atm fee', 'overdraft'],
        'Transfer': ['transfer', 'computerline', 'zelle', 'venmo'],
        'Dividend/Interest': ['dividend', 'interest'],
    }
    
    MERCHANT_MAPPINGS = {
        'kroger': 'Kroger', 'qdoba': 'Qdoba', 'chipotle': 'Chipotle',
        'panda express': 'Panda Express', 'harpers': "Harper's Restaurant",
        'curry house': 'Curry House', 'subway': 'Subway', 'taco bell': 'Taco Bell',
        'domino': "Domino's", 'uber': 'Uber', 'spotify': 'Spotify',
        'patreon': 'Patreon', 'medium': 'Medium', 'claude.ai': 'Claude.ai',
        'mint mobile': 'Mint Mobile', 'best buy': 'Best Buy', 'bestbuy': 'Best Buy',
        'michigan flyer': 'Michigan Flyer', 'target': 'Target', 'conrads': "Conrad's",
        'trust medical': 'Trust Medical', 'skyvue': 'Skyvue (Rent)',
        'studio at 414': 'Studio at 414', 'oades': "Oade's Party Store",
        'amazon': 'Amazon', 'netflix': 'Netflix',
    }
    
    @classmethod
    def categorize(cls, description: str) -> Tuple[str, str]:
        """Categorize a transaction and extract merchant name."""
        desc_lower = description.lower()
        
        # Find category
        category = 'Other'
        for cat, patterns in cls.CATEGORY_PATTERNS.items():
            for pattern in patterns:
                if pattern in desc_lower:
                    category = cat
                    break
            if category != 'Other':
                break
        
        # Extract merchant
        merchant = cls._extract_merchant(description)
        return category, merchant
    
    @classmethod
    def _extract_merchant(cls, description: str) -> str:
        """Extract clean merchant name from description"""
        desc_lower = description.lower()
        
        # Check known merchants
        for pattern, clean_name in cls.MERCHANT_MAPPINGS.items():
            if pattern in desc_lower:
                return clean_name
        
        # Clean up description
        merchant = description
        prefixes = [
            r'Withdrawal Debit Card', r'Withdrawal POS', r'Recurring Withdrawal',
            r'Withdrawal ACH', r'Deposit', r'Card Nbr\. Ending:.*',
            r'#\d+', r'\d{10,}', r'TYPE:.*', r'ID:.*', r'DATA:.*',
        ]
        
        for pattern in prefixes:
            merchant = re.sub(pattern, '', merchant, flags=re.IGNORECASE)
        
        merchant = ' '.join(merchant.split())
        return merchant[:35] if merchant else 'Unknown'
    
    @classmethod
    def is_recurring(cls, description: str) -> bool:
        """Check if transaction appears to be recurring"""
        desc_lower = description.lower()
        return any(ind in desc_lower for ind in ['recurring', 'subscription', 'monthly', 'annual'])


# ============================================================================
# PDF PARSER
# ============================================================================

class MSUFCUStatementParser:
    """Parser for MSUFCU bank statements"""
    
    ACCOUNT_PATTERNS = [
        (r'SPARTAN SAVER\s*-\s*(\d+)', 'SPARTAN SAVER', 'savings'),
        (r'SAVINGS BUILDER\s*-\s*(\d+)', 'SAVINGS BUILDER', 'savings'),
        (r'TOTALLY GREEN CHECKING\s*-\s*(\d+)', 'TOTALLY GREEN CHECKING', 'checking'),
        (r'MONEY MARKET\s*-\s*(\d+)', 'MONEY MARKET', 'savings'),
        (r'CERTIFICATE\s*-\s*(\d+)', 'CERTIFICATE', 'cd'),
    ]
    
    def __init__(self, pdf_path: str):
        self.pdf_path = pdf_path
        self.raw_text = ""
        self.pages = []
        
    def extract_text(self) -> str:
        """Extract text from PDF"""
        with pdfplumber.open(self.pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    self.pages.append(text)
                    self.raw_text += text + "\n\n"
        return self.raw_text
    
    def parse(self) -> BankStatement:
        """Parse the PDF and return a BankStatement object"""
        if not self.raw_text:
            self.extract_text()
        
        # Parse header
        header = self._parse_header()
        
        statement = BankStatement(
            statement_period_start=header.get('period_start', ''),
            statement_period_end=header.get('period_end', ''),
            account_number=header.get('account_number', ''),
            customer_name=header.get('customer_name', ''),
            customer_address=header.get('customer_address', ''),
            bank_name='MSUFCU - MSU Federal Credit Union'
        )
        
        # Parse accounts
        sections = self._find_account_sections()
        for acc_id, name, acc_type, start, end in sections:
            section_text = self.raw_text[start:end]
            account = self._parse_account_section(section_text, name, acc_id, acc_type)
            statement.accounts.append(account)
        
        # Parse YTD
        ytd_match = re.search(r'YEAR-TO-DATE SUMMARIES\s+Dividends Paid\s+([\d.]+)', self.raw_text)
        if ytd_match:
            statement.year_to_date_dividends = float(ytd_match.group(1))
        
        return statement
    
    def _parse_header(self) -> Dict[str, str]:
        """Parse statement header"""
        info = {}
        
        # Period
        period_match = re.search(
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+\s+\d{4})\s+to\s+'
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+\s+\d{4})',
            self.raw_text
        )
        if period_match:
            info['period_start'] = period_match.group(1)
            info['period_end'] = period_match.group(2)
        
        # Account number
        acct_match = re.search(r'Account Number:\s*(\d+)', self.raw_text)
        if acct_match:
            info['account_number'] = acct_match.group(1)
        
        # Customer name
        name_match = re.search(r'1-800-MSU-4YOU\s+([A-Z][A-Z\s]+)\s+\d+', self.raw_text)
        if name_match:
            info['customer_name'] = name_match.group(1).strip()
        
        return info
    
    def _find_account_sections(self) -> List[Tuple[str, str, str, int, int]]:
        """Find all account sections"""
        sections = []
        
        for pattern, name, acc_type in self.ACCOUNT_PATTERNS:
            for match in re.finditer(pattern, self.raw_text):
                account_id = match.group(1)
                start_pos = match.start()
                sections.append((account_id, name, acc_type, start_pos, None))
        
        sections.sort(key=lambda x: x[3])
        
        result = []
        for i, (acc_id, name, acc_type, start, _) in enumerate(sections):
            if i < len(sections) - 1:
                end = sections[i + 1][3]
            else:
                ytd_match = re.search(r'YEAR-TO-DATE SUMMARIES', self.raw_text[start:])
                end = start + ytd_match.start() if ytd_match else len(self.raw_text)
            result.append((acc_id, name, acc_type, start, end))
        
        return result
    
    def _parse_account_section(self, section_text: str, name: str, 
                                acc_id: str, acc_type: str) -> Account:
        """Parse a single account section"""
        account = Account(name=name, account_id=acc_id, account_type=acc_type)
        
        # Dividends YTD
        div_match = re.search(r'Dividends Earned YTD:\s*\$?([\d,]+\.?\d*)', section_text)
        if div_match:
            account.dividends_ytd = float(div_match.group(1).replace(',', ''))
        
        # APY
        apy_match = re.search(r'Annual Percentage Yield Earned\s*([\d.]+)%', section_text)
        if apy_match:
            account.apy = float(apy_match.group(1))
        
        # Transactions
        account.transactions = self._parse_transactions(section_text)
        
        # Balances
        for trans in account.transactions:
            if 'Balance Forward' in trans.description:
                account.opening_balance = trans.balance
            if 'Ending Balance' in trans.description:
                account.closing_balance = trans.balance
        
        if account.closing_balance == 0 and account.transactions:
            account.closing_balance = account.transactions[-1].balance
        
        return account
    
    def _parse_transactions(self, text: str) -> List[Transaction]:
        """Parse transaction lines"""
        transactions = []
        lines = text.split('\n')
        
        trans_pattern = re.compile(
            r'^(\d{2}-\d{2})\s+(?:(\d{2}-\d{2})\s+)?(-?[\d,]+\.?\d*)\s+([\d,]+\.?\d*)\s+(.+)$'
        )
        balance_pattern = re.compile(
            r'^(\d{2}-\d{2})\s+([\d,]+\.?\d*)\s+(Balance Forward|Ending Balance)$'
        )
        
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line:
                i += 1
                continue
            
            # Balance pattern
            balance_match = balance_pattern.match(line)
            if balance_match:
                trans = Transaction(
                    post_date=balance_match.group(1),
                    trans_date=None,
                    amount=0.0,
                    balance=float(balance_match.group(2).replace(',', '')),
                    description=balance_match.group(3)
                )
                transactions.append(trans)
                i += 1
                continue
            
            # Transaction pattern
            trans_match = trans_pattern.match(line)
            if trans_match:
                amount = float(trans_match.group(3).replace(',', ''))
                description = trans_match.group(5)
                
                # Collect continuation lines
                j = i + 1
                while j < len(lines) and lines[j].strip() and not re.match(r'^\d{2}-\d{2}', lines[j].strip()):
                    if 'Card Nbr' not in lines[j]:
                        description += ' ' + lines[j].strip()
                    j += 1
                
                category, merchant = TransactionCategorizer.categorize(description)
                
                trans = Transaction(
                    post_date=trans_match.group(1),
                    trans_date=trans_match.group(2),
                    amount=amount,
                    balance=float(trans_match.group(4).replace(',', '')),
                    description=description.strip(),
                    category=category,
                    merchant=merchant,
                    is_recurring=TransactionCategorizer.is_recurring(description)
                )
                transactions.append(trans)
                i = j
                continue
            
            i += 1
        
        return transactions


# ============================================================================
# ANALYZER
# ============================================================================

class StatementAnalyzer:
    """Analyzes bank statement data"""
    
    def __init__(self, statement: BankStatement):
        self.statement = statement
        self.all_transactions = []
        for account in statement.accounts:
            for trans in account.transactions:
                if trans.amount != 0:
                    self.all_transactions.append(trans)
    
    def get_spending_by_category(self) -> Dict[str, float]:
        """Get spending by category"""
        spending = {}
        for trans in self.all_transactions:
            if trans.amount < 0 and trans.category != 'Transfer':
                category = trans.category or 'Other'
                spending[category] = spending.get(category, 0) + abs(trans.amount)
        return dict(sorted(spending.items(), key=lambda x: x[1], reverse=True))
    
    def get_spending_by_merchant(self, top_n: int = 10) -> Dict[str, float]:
        """Get spending by merchant"""
        spending = {}
        for trans in self.all_transactions:
            if trans.amount < 0 and trans.category != 'Transfer':
                merchant = trans.merchant or 'Unknown'
                spending[merchant] = spending.get(merchant, 0) + abs(trans.amount)
        sorted_spending = dict(sorted(spending.items(), key=lambda x: x[1], reverse=True))
        return dict(list(sorted_spending.items())[:top_n])
    
    def get_total_expenses(self) -> float:
        """Get total expenses (excluding transfers)"""
        return sum(abs(t.amount) for t in self.all_transactions 
                   if t.amount < 0 and t.category != 'Transfer')
    
    def get_total_income(self) -> float:
        """Get total income (excluding transfers)"""
        return sum(t.amount for t in self.all_transactions 
                   if t.amount > 0 and t.category not in ['Transfer', 'Dividend/Interest'])
    
    def get_subscriptions(self) -> List[Dict]:
        """Get subscription transactions"""
        subs = []
        for trans in self.all_transactions:
            if trans.category == 'Subscriptions' or trans.is_recurring:
                subs.append({
                    'merchant': trans.merchant,
                    'amount': abs(trans.amount),
                    'date': trans.post_date
                })
        return subs
    
    def get_daily_spending(self) -> Dict[str, float]:
        """Get daily spending totals"""
        daily = {}
        for trans in self.all_transactions:
            if trans.amount < 0:
                daily[trans.post_date] = daily.get(trans.post_date, 0) + abs(trans.amount)
        return dict(sorted(daily.items()))


# ============================================================================
# GUI APPLICATION
# ============================================================================

class BankStatementApp:
    """Main GUI Application"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("Bank Statement Analyzer")
        self.root.geometry("1200x800")
        self.root.minsize(1000, 700)
        
        # Configure style
        self.style = ttk.Style()
        self.style.theme_use('clam')
        
        # Data
        self.statement = None
        self.analyzer = None
        self.current_file = None
        
        # Build UI
        self._create_menu()
        self._create_main_layout()
        
    def _create_menu(self):
        """Create menu bar"""
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)
        
        # File menu
        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Open PDF...", command=self.open_file, accelerator="Ctrl+O")
        file_menu.add_separator()
        file_menu.add_command(label="Export CSV...", command=self.export_csv)
        file_menu.add_command(label="Export JSON...", command=self.export_json)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        
        # Help menu
        help_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Help", menu=help_menu)
        help_menu.add_command(label="About", command=self.show_about)
        
        # Keyboard shortcuts
        self.root.bind('<Control-o>', lambda e: self.open_file())
        
    def _create_main_layout(self):
        """Create main application layout"""
        # Main container
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Top section - File selection
        top_frame = ttk.LabelFrame(main_frame, text="Select Statement", padding="10")
        top_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.file_label = ttk.Label(top_frame, text="No file selected", foreground="gray")
        self.file_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        self.open_btn = ttk.Button(top_frame, text="📂 Open PDF", command=self.open_file)
        self.open_btn.pack(side=tk.RIGHT, padx=(10, 0))
        
        # Progress bar
        self.progress = ttk.Progressbar(top_frame, mode='indeterminate')
        
        # Notebook for tabs
        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        
        # Create tabs
        self._create_summary_tab()
        self._create_transactions_tab()
        self._create_charts_tab()
        self._create_details_tab()
        
    def _create_summary_tab(self):
        """Create summary tab"""
        summary_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(summary_frame, text="📊 Summary")
        
        # Summary text
        self.summary_text = scrolledtext.ScrolledText(
            summary_frame, wrap=tk.WORD, font=('Consolas', 10), height=30
        )
        self.summary_text.pack(fill=tk.BOTH, expand=True)
        self.summary_text.insert(tk.END, "Open a PDF file to see the analysis...")
        self.summary_text.config(state=tk.DISABLED)
        
    def _create_transactions_tab(self):
        """Create transactions tab"""
        trans_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(trans_frame, text="📋 Transactions")
        
        # Filter frame
        filter_frame = ttk.Frame(trans_frame)
        filter_frame.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(filter_frame, text="Filter by Category:").pack(side=tk.LEFT)
        self.category_filter = ttk.Combobox(filter_frame, state='readonly', width=25)
        self.category_filter.pack(side=tk.LEFT, padx=(5, 0))
        self.category_filter.bind('<<ComboboxSelected>>', self._filter_transactions)
        
        # Treeview for transactions
        columns = ('Date', 'Amount', 'Category', 'Merchant', 'Description')
        self.trans_tree = ttk.Treeview(trans_frame, columns=columns, show='headings', height=20)
        
        # Column configuration
        self.trans_tree.heading('Date', text='Date')
        self.trans_tree.heading('Amount', text='Amount')
        self.trans_tree.heading('Category', text='Category')
        self.trans_tree.heading('Merchant', text='Merchant')
        self.trans_tree.heading('Description', text='Description')
        
        self.trans_tree.column('Date', width=80, anchor='center')
        self.trans_tree.column('Amount', width=100, anchor='e')
        self.trans_tree.column('Category', width=150)
        self.trans_tree.column('Merchant', width=150)
        self.trans_tree.column('Description', width=400)
        
        # Scrollbar
        scrollbar = ttk.Scrollbar(trans_frame, orient=tk.VERTICAL, command=self.trans_tree.yview)
        self.trans_tree.configure(yscrollcommand=scrollbar.set)
        
        self.trans_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
    def _create_charts_tab(self):
        """Create charts tab"""
        self.charts_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(self.charts_frame, text="📈 Charts")
        
        # Placeholder
        self.chart_placeholder = ttk.Label(
            self.charts_frame, text="Open a PDF file to see charts...",
            font=('Arial', 12), foreground='gray'
        )
        self.chart_placeholder.pack(expand=True)
        
    def _create_details_tab(self):
        """Create details tab"""
        details_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(details_frame, text="🔍 Details")
        
        # Account details
        self.details_text = scrolledtext.ScrolledText(
            details_frame, wrap=tk.WORD, font=('Consolas', 10), height=30
        )
        self.details_text.pack(fill=tk.BOTH, expand=True)
        self.details_text.insert(tk.END, "Open a PDF file to see account details...")
        self.details_text.config(state=tk.DISABLED)
        
    def open_file(self):
        """Open file dialog and process PDF"""
        filetypes = [('PDF files', '*.pdf'), ('All files', '*.*')]
        filepath = filedialog.askopenfilename(
            title="Select Bank Statement PDF",
            filetypes=filetypes
        )
        
        if filepath:
            self.current_file = filepath
            self.file_label.config(text=f"Loading: {os.path.basename(filepath)}...", foreground="blue")
            
            # Show progress
            self.progress.pack(side=tk.RIGHT, padx=(10, 0))
            self.progress.start()
            
            # Process in background thread
            thread = threading.Thread(target=self._process_pdf, args=(filepath,))
            thread.start()
            
    def _process_pdf(self, filepath: str):
        """Process PDF file (runs in background thread)"""
        try:
            # Parse PDF
            parser = MSUFCUStatementParser(filepath)
            self.statement = parser.parse()
            self.analyzer = StatementAnalyzer(self.statement)
            
            # Update UI (must be done in main thread)
            self.root.after(0, self._update_ui)
            
        except Exception as e:
            self.root.after(0, lambda: self._show_error(str(e)))
            
    def _update_ui(self):
        """Update all UI elements with parsed data"""
        # Stop progress
        self.progress.stop()
        self.progress.pack_forget()
        
        # Update file label
        self.file_label.config(
            text=f"✓ {os.path.basename(self.current_file)}",
            foreground="green"
        )
        
        # Update all tabs
        self._update_summary()
        self._update_transactions()
        self._update_charts()
        self._update_details()
        
    def _update_summary(self):
        """Update summary tab"""
        self.summary_text.config(state=tk.NORMAL)
        self.summary_text.delete(1.0, tk.END)
        
        s = self.statement
        a = self.analyzer
        
        # Build summary text
        lines = []
        lines.append("=" * 60)
        lines.append("         BANK STATEMENT ANALYSIS REPORT")
        lines.append("=" * 60)
        lines.append(f"\n📅 Period: {s.statement_period_start} to {s.statement_period_end}")
        lines.append(f"🏦 Bank: {s.bank_name}")
        lines.append(f"👤 Customer: {s.customer_name}")
        lines.append(f"🔢 Account: {s.account_number}")
        
        # Account balances
        lines.append("\n" + "-" * 50)
        lines.append("ACCOUNT BALANCES")
        lines.append("-" * 50)
        
        total_balance = 0
        for account in s.accounts:
            lines.append(f"\n  📊 {account.name}")
            lines.append(f"     Opening:  ${account.opening_balance:>12,.2f}")
            lines.append(f"     Closing:  ${account.closing_balance:>12,.2f}")
            change_icon = "📈" if account.net_change >= 0 else "📉"
            lines.append(f"     Change:   ${account.net_change:>+12,.2f} {change_icon}")
            if account.apy:
                lines.append(f"     APY: {account.apy}%")
            total_balance += account.closing_balance
        
        lines.append(f"\n  💰 TOTAL BALANCE: ${total_balance:>12,.2f}")
        
        # Spending summary
        expenses = a.get_total_expenses()
        lines.append("\n" + "-" * 50)
        lines.append("SPENDING SUMMARY")
        lines.append("-" * 50)
        lines.append(f"\n  💵 Total Expenses: ${expenses:>12,.2f}")
        lines.append(f"  📊 Daily Average:  ${expenses/30:>12,.2f}")
        
        # By category
        lines.append("\n" + "-" * 50)
        lines.append("SPENDING BY CATEGORY")
        lines.append("-" * 50 + "\n")
        
        categories = a.get_spending_by_category()
        max_cat = max(categories.values()) if categories else 1
        
        for cat, amount in categories.items():
            pct = (amount / expenses * 100) if expenses > 0 else 0
            bar_len = int((amount / max_cat) * 20)
            bar = "█" * bar_len + "░" * (20 - bar_len)
            lines.append(f"  {cat:25} {bar} ${amount:>9,.2f} ({pct:5.1f}%)")
        
        # Top merchants
        lines.append("\n" + "-" * 50)
        lines.append("TOP MERCHANTS")
        lines.append("-" * 50 + "\n")
        
        merchants = a.get_spending_by_merchant(10)
        for i, (merchant, amount) in enumerate(merchants.items(), 1):
            lines.append(f"  {i:2}. {merchant:28} ${amount:>10,.2f}")
        
        # Subscriptions
        lines.append("\n" + "-" * 50)
        lines.append("SUBSCRIPTIONS & RECURRING")
        lines.append("-" * 50 + "\n")
        
        subs = a.get_subscriptions()
        sub_total = 0
        for item in subs:
            lines.append(f"  • {item['merchant']:28} ${item['amount']:>8,.2f}")
            sub_total += item['amount']
        lines.append(f"\n  📱 Total Subscriptions: ${sub_total:,.2f}/month")
        
        # YTD
        lines.append("\n" + "-" * 50)
        lines.append(f"💹 Year-to-Date Dividends: ${s.year_to_date_dividends:,.2f}")
        lines.append("=" * 60)
        
        self.summary_text.insert(tk.END, "\n".join(lines))
        self.summary_text.config(state=tk.DISABLED)
        
    def _update_transactions(self):
        """Update transactions tab"""
        # Clear existing
        for item in self.trans_tree.get_children():
            self.trans_tree.delete(item)
        
        # Get categories for filter
        categories = set(['All'])
        
        # Add transactions
        for trans in self.analyzer.all_transactions:
            amount_str = f"${trans.amount:+,.2f}"
            self.trans_tree.insert('', tk.END, values=(
                trans.post_date,
                amount_str,
                trans.category,
                trans.merchant,
                trans.description[:60]
            ))
            categories.add(trans.category)
        
        # Update filter
        self.category_filter['values'] = sorted(list(categories))
        self.category_filter.set('All')
        
    def _filter_transactions(self, event=None):
        """Filter transactions by category"""
        selected = self.category_filter.get()
        
        # Clear and repopulate
        for item in self.trans_tree.get_children():
            self.trans_tree.delete(item)
        
        for trans in self.analyzer.all_transactions:
            if selected == 'All' or trans.category == selected:
                amount_str = f"${trans.amount:+,.2f}"
                self.trans_tree.insert('', tk.END, values=(
                    trans.post_date,
                    amount_str,
                    trans.category,
                    trans.merchant,
                    trans.description[:60]
                ))
                
    def _update_charts(self):
        """Update charts tab"""
        # Clear existing
        for widget in self.charts_frame.winfo_children():
            widget.destroy()
        
        # Create figure
        fig = Figure(figsize=(12, 8), dpi=100)
        fig.suptitle('Spending Analysis', fontsize=14, fontweight='bold')
        
        # Pie chart - Spending by Category
        ax1 = fig.add_subplot(2, 2, 1)
        categories = self.analyzer.get_spending_by_category()
        
        if categories:
            # Combine small categories
            threshold = sum(categories.values()) * 0.03
            main_cats = {k: v for k, v in categories.items() if v >= threshold}
            other = sum(v for k, v in categories.items() if v < threshold)
            if other > 0:
                main_cats['Other'] = main_cats.get('Other', 0) + other
            
            colors = plt.cm.Set3(range(len(main_cats)))
            ax1.pie(main_cats.values(), labels=main_cats.keys(), autopct='%1.1f%%',
                   colors=colors, startangle=90)
            ax1.set_title('Spending by Category')
        
        # Bar chart - Top Merchants
        ax2 = fig.add_subplot(2, 2, 2)
        merchants = self.analyzer.get_spending_by_merchant(8)
        
        if merchants:
            names = list(merchants.keys())
            amounts = list(merchants.values())
            colors = plt.cm.viridis([x/max(amounts) for x in amounts])
            bars = ax2.barh(range(len(names)), amounts, color=colors)
            ax2.set_yticks(range(len(names)))
            ax2.set_yticklabels([n[:20] for n in names], fontsize=8)
            ax2.set_xlabel('Amount ($)')
            ax2.set_title('Top Merchants')
            ax2.invert_yaxis()
        
        # Line chart - Daily Spending
        ax3 = fig.add_subplot(2, 2, 3)
        daily = self.analyzer.get_daily_spending()
        
        if daily:
            dates = list(daily.keys())
            amounts = list(daily.values())
            ax3.fill_between(range(len(dates)), amounts, alpha=0.3, color='steelblue')
            ax3.plot(range(len(dates)), amounts, 'o-', color='steelblue', markersize=4)
            ax3.set_xticks(range(0, len(dates), max(1, len(dates)//10)))
            ax3.set_xticklabels([dates[i] for i in range(0, len(dates), max(1, len(dates)//10))],
                              rotation=45, ha='right', fontsize=8)
            ax3.set_ylabel('Amount ($)')
            ax3.set_title('Daily Spending')
            
            avg = sum(amounts) / len(amounts)
            ax3.axhline(y=avg, color='red', linestyle='--', label=f'Avg: ${avg:.2f}')
            ax3.legend()
        
        # Summary box
        ax4 = fig.add_subplot(2, 2, 4)
        ax4.axis('off')
        
        total_balance = self.statement.total_balance
        total_expenses = self.analyzer.get_total_expenses()
        subs_total = sum(s['amount'] for s in self.analyzer.get_subscriptions())
        
        summary_text = f"""
        ╔════════════════════════════════════╗
        ║        MONTHLY SUMMARY             ║
        ╠════════════════════════════════════╣
        ║                                    ║
        ║  Total Balance:    ${total_balance:>12,.2f} ║
        ║                                    ║
        ║  Total Spending:   ${total_expenses:>12,.2f} ║
        ║                                    ║
        ║  Daily Average:    ${total_expenses/30:>12,.2f} ║
        ║                                    ║
        ║  Subscriptions:    ${subs_total:>12,.2f} ║
        ║                                    ║
        ╚════════════════════════════════════╝
        """
        
        ax4.text(0.5, 0.5, summary_text, transform=ax4.transAxes,
                fontsize=10, family='monospace',
                verticalalignment='center', horizontalalignment='center',
                bbox=dict(boxstyle='round', facecolor='lightgray', alpha=0.8))
        
        fig.tight_layout(rect=[0, 0, 1, 0.96])
        
        # Add to frame
        canvas = FigureCanvasTkAgg(fig, self.charts_frame)
        canvas.draw()
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
    def _update_details(self):
        """Update details tab"""
        self.details_text.config(state=tk.NORMAL)
        self.details_text.delete(1.0, tk.END)
        
        s = self.statement
        
        lines = []
        lines.append("ACCOUNT DETAILS")
        lines.append("=" * 60)
        
        for account in s.accounts:
            lines.append(f"\n{account.name} (ID: {account.account_id})")
            lines.append("-" * 40)
            lines.append(f"  Type: {account.account_type.capitalize()}")
            lines.append(f"  Opening Balance: ${account.opening_balance:,.2f}")
            lines.append(f"  Closing Balance: ${account.closing_balance:,.2f}")
            lines.append(f"  Net Change: ${account.net_change:+,.2f}")
            lines.append(f"  Dividends YTD: ${account.dividends_ytd:,.2f}")
            if account.apy:
                lines.append(f"  APY: {account.apy}%")
            lines.append(f"  Transaction Count: {len(account.transactions)}")
            
            # Transaction breakdown
            debits = sum(abs(t.amount) for t in account.transactions if t.amount < 0)
            credits = sum(t.amount for t in account.transactions if t.amount > 0)
            lines.append(f"  Total Debits: ${debits:,.2f}")
            lines.append(f"  Total Credits: ${credits:,.2f}")
        
        lines.append("\n" + "=" * 60)
        lines.append(f"Statement Period: {s.statement_period_start} - {s.statement_period_end}")
        lines.append(f"Account Number: {s.account_number}")
        lines.append(f"Customer: {s.customer_name}")
        lines.append(f"YTD Dividends: ${s.year_to_date_dividends:,.2f}")
        
        self.details_text.insert(tk.END, "\n".join(lines))
        self.details_text.config(state=tk.DISABLED)
        
    def _show_error(self, message: str):
        """Show error message"""
        self.progress.stop()
        self.progress.pack_forget()
        self.file_label.config(text="Error loading file", foreground="red")
        messagebox.showerror("Error", f"Failed to process PDF:\n\n{message}")
        
    def export_csv(self):
        """Export transactions to CSV"""
        if not self.statement:
            messagebox.showwarning("Warning", "Please open a PDF file first.")
            return
        
        filepath = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile="transactions.csv"
        )
        
        if filepath:
            df = self.statement.to_dataframe()
            df.to_csv(filepath, index=False)
            messagebox.showinfo("Success", f"Exported to:\n{filepath}")
            
    def export_json(self):
        """Export statement to JSON"""
        if not self.statement:
            messagebox.showwarning("Warning", "Please open a PDF file first.")
            return
        
        filepath = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON files", "*.json")],
            initialfile="statement.json"
        )
        
        if filepath:
            # Build JSON-serializable dict
            data = {
                'period': f"{self.statement.statement_period_start} - {self.statement.statement_period_end}",
                'account_number': self.statement.account_number,
                'customer': self.statement.customer_name,
                'total_balance': self.statement.total_balance,
                'total_expenses': self.analyzer.get_total_expenses(),
                'spending_by_category': self.analyzer.get_spending_by_category(),
                'top_merchants': self.analyzer.get_spending_by_merchant(),
                'subscriptions': self.analyzer.get_subscriptions(),
                'ytd_dividends': self.statement.year_to_date_dividends
            }
            
            with open(filepath, 'w') as f:
                json.dump(data, f, indent=2)
            messagebox.showinfo("Success", f"Exported to:\n{filepath}")
            
    def show_about(self):
        """Show about dialog"""
        messagebox.showinfo(
            "About",
            "Bank Statement Analyzer\n\n"
            "Version 1.0\n\n"
            "A tool for analyzing MSUFCU bank statement PDFs.\n\n"
            "Features:\n"
            "• PDF parsing with pdfplumber\n"
            "• Automatic transaction categorization\n"
            "• Spending analysis & charts\n"
            "• Export to CSV/JSON"
        )


# ============================================================================
# MAIN
# ============================================================================

def main():
    """Main entry point"""
    root = tk.Tk()
    app = BankStatementApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()