"""
VIOP command - Turkish derivatives (futures and options) contracts.
"""

from typing import Annotated

import typer

from borsapy.cli.formatters import OutputFormat, output_csv, output_json, output_table
from borsapy.cli.utils import console, format_number, handle_error


def viop(
    symbol: Annotated[
        str,
        typer.Argument(help="Underlying symbol (e.g., THYAO, XU030, USDTRY, XAUTRY)"),
    ],
    output: Annotated[
        OutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = "table",
) -> None:
    """
    Get the VIOP futures and options of an underlying symbol.

    Examples:
        borsapy viop XU030
        borsapy viop THYAO
        borsapy viop XAUTRY -o json
    """
    from rich.table import Table

    import borsapy as bp

    symbol = symbol.strip().upper()

    with console.status(f"[bold green]Fetching VIOP contracts for {symbol}..."):
        try:
            contracts = bp.VIOP().get_by_symbol(symbol)
        except Exception as e:
            handle_error(e, symbol)
            raise typer.Exit(1) from None

    if contracts.empty:
        console.print(f"[yellow]No contracts found for '{symbol}'[/yellow]")
        raise typer.Exit(0)

    if output == "json":
        output_json(contracts)
    elif output == "csv":
        output_csv(contracts)
    else:
        table = Table(title=f"{symbol} VIOP Contracts", show_header=True, header_style="bold cyan")
        table.add_column("Code", style="bold")
        table.add_column("Contract")
        table.add_column("Price", justify="right")
        table.add_column("Change %", justify="right")
        for _, row in contracts.iterrows():
            table.add_row(
                row["code"],
                row["contract"],
                format_number(row["price"]),
                format_number(row["change"]),
            )
        output_table(table)
