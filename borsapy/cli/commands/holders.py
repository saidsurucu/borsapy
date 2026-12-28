"""
Holders command - Major shareholders of a stock.
"""

from typing import Annotated

import typer

from borsapy.cli.formatters import OutputFormat, output_csv, output_json, output_table
from borsapy.cli.utils import console, format_number, handle_error


def holders(
    symbol: Annotated[str, typer.Argument(help="Stock symbol (e.g., THYAO, ASELS)")],
    limit: Annotated[
        int,
        typer.Option("--limit", "-n", help="Limit number of results"),
    ] = 20,
    output: Annotated[
        OutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = "table",
) -> None:
    """
    Get holder information for a stock.

    Shows the major shareholders reported to KAP.

    Examples:
        borsapy holders THYAO
        borsapy holders THYAO -o json
    """
    from rich.table import Table

    import borsapy as bp

    symbol = symbol.strip().upper()

    with console.status(f"[bold green]Fetching holder data for {symbol}..."):
        try:
            ticker = bp.Ticker(symbol)

            # Major holders
            df = ticker.major_holders

            if df is None or df.empty:
                console.print(
                    f"[yellow]No major holders found for {symbol}[/yellow]"
                )
                raise typer.Exit(0)

            if output == "json":
                output_json(df)
            elif output == "csv":
                output_csv(df)
            else:
                table = Table(
                    title=f"{symbol} Major Holders",
                    show_header=True,
                    header_style="bold cyan",
                )
                table.add_column("#", style="dim")
                table.add_column("Holder", style="bold")
                table.add_column("Percentage", justify="right")

                for i, (_, row) in enumerate(df.head(limit).iterrows(), 1):
                    holder = row.get("holder_name", row.get("Holder", "-"))
                    pct = row.get("Percentage", row.get("percentage"))
                    pct_str = f"{format_number(pct)}%" if pct else "-"

                    table.add_row(
                        str(i),
                        str(holder)[:50],
                        pct_str,
                    )

                output_table(table)

                total = df["Percentage"].sum() if "Percentage" in df.columns else None
                if total:
                    console.print(
                        f"\n[dim]Total disclosed: {format_number(total)}%[/dim]"
                    )

        except Exception as e:
            handle_error(e, symbol)
            raise typer.Exit(1) from None
