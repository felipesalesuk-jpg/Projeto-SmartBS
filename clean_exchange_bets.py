#!/usr/bin/env python3
"""
Limpa e ajusta a base exportada do Betfair ExchangeBet Settled.

O script normaliza datas, converte valores monetários para números, extrai
campos estruturados da descrição e grava um novo CSV mais consistente.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from pathlib import Path
from typing import Dict, Iterable, Optional

PT_MONTHS = {
    "jan": 1,
    "fev": 2,
    "mar": 3,
    "abr": 4,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8,
    "set": 9,
    "out": 10,
    "nov": 11,
    "dez": 12,
}

FIXTURE_PATTERN = re.compile(
    r"(?P<fixture>.+?(?:\s+[xX]\s+|\s+vs\s+|\s+v\s+).+?)\s+(?P<market>[^|]+)"
)
BET_ID_PATTERN = re.compile(r"ID Aposta Betfair\s+([0-9:]+)", re.IGNORECASE)
EVENT_PATTERN = re.compile(r"Evento\s+(.+)", re.IGNORECASE)
DEVICE_PATTERN = re.compile(r"Dispositivo\s+(.+)", re.IGNORECASE)


def normalize_cell(value: Optional[str]) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ").strip()
    return text


def parse_pt_datetime(raw: Optional[str]) -> Optional[datetime]:
    text = normalize_cell(raw)
    if not text or text in {"--", "-"}:
        return None
    parts = text.split()
    if not parts:
        return None
    date_token = parts[0]
    time_token = parts[1] if len(parts) > 1 else "00:00:00"
    try:
        day_str, month_token, year_str = date_token.split("-")
        month = PT_MONTHS[month_token.lower()]
        year = int(year_str)
        year = year + 2000 if year < 100 else year
        day = int(day_str)
    except (ValueError, KeyError):
        return None
    time_parts = time_token.split(":")
    try:
        hour = int(time_parts[0])
        minute = int(time_parts[1]) if len(time_parts) > 1 else 0
        second = int(time_parts[2]) if len(time_parts) > 2 else 0
    except ValueError:
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def parse_decimal(raw: Optional[str]) -> Optional[Decimal]:
    text = normalize_cell(raw)
    if not text or text in {"--", "-"}:
        return None
    cleaned = (
        text.replace("R$", "")
        .replace(" ", "")
        .replace("\u2212", "-")
        .replace(",", ".")
    )
    if cleaned.count(".") > 1:
        parts = cleaned.split(".")
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_description(raw: Optional[str]) -> Dict[str, Optional[str]]:
    text = normalize_cell(raw)
    info: Dict[str, Optional[str]] = {
        "partida": None,
        "mercado": None,
        "id_aposta": None,
        "horario_evento": None,
        "dispositivo": None,
    }
    if not text:
        return info
    segments = [segment.strip() for segment in text.split("|") if segment.strip()]
    if segments:
        match = FIXTURE_PATTERN.match(segments[0])
        if match:
            info["partida"] = match.group("fixture").strip()
            info["mercado"] = match.group("market").strip()
        else:
            info["mercado"] = segments[0]
    for segment in segments[1:]:
        if info["id_aposta"] is None:
            bet_match = BET_ID_PATTERN.search(segment)
            if bet_match:
                info["id_aposta"] = bet_match.group(1)
                continue
        if info["horario_evento"] is None:
            event_match = EVENT_PATTERN.search(segment)
            if event_match:
                info["horario_evento"] = parse_pt_datetime(event_match.group(1))
                continue
        if info["dispositivo"] is None:
            device_match = DEVICE_PATTERN.search(segment)
            if device_match:
                info["dispositivo"] = device_match.group(1).strip()
    return info


def build_row(raw_row: Dict[str, str]) -> Dict[str, Optional[object]]:
    descricao = raw_row.get("Descrição") or raw_row.get("Descri��o") or ""
    cotacoes = raw_row.get("Cotações") or raw_row.get("Cota��es")
    desc_info = parse_description(descricao)
    tipo = normalize_cell(raw_row.get("Tipo")).title() or None
    status = normalize_cell(raw_row.get("Status")).title() or None
    cotacao_val = parse_decimal(cotacoes)
    valor_apostado = parse_decimal(raw_row.get("Valor Apostado (R$)"))
    risco = parse_decimal(raw_row.get("Risco (R$)"))
    if risco is None and valor_apostado is not None:
        if (tipo or "").lower() == "a favor":
            risco = valor_apostado
        elif (tipo or "").lower() == "contra" and cotacao_val is not None:
            risco = (valor_apostado * (cotacao_val - Decimal("1"))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
    return {
        "data_realizada": parse_pt_datetime(raw_row.get("Realizada")),
        "data_resolvida": parse_pt_datetime(raw_row.get("Resolvida")),
        "horario_evento": desc_info.get("horario_evento"),
        "partida": desc_info.get("partida"),
        "mercado": desc_info.get("mercado"),
        "tipo": tipo,
        "cotacao": cotacao_val,
        "valor_apostado": valor_apostado,
        "risco": risco,
        "lucro_prejuizo": parse_decimal(raw_row.get("Lucro/Perda")),
        "status": status,
        "id_aposta": desc_info.get("id_aposta"),
        "dispositivo": desc_info.get("dispositivo"),
        "descricao_original": descricao or None,
    }


def format_cell(value: Optional[object]) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, Decimal):
        return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):f}"
    return str(value)


OUTPUT_FIELDS = [
    "data_realizada",
    "data_resolvida",
    "horario_evento",
    "partida",
    "mercado",
    "tipo",
    "cotacao",
    "valor_apostado",
    "risco",
    "lucro_prejuizo",
    "status",
    "id_aposta",
    "dispositivo",
    "descricao_original",
]


def iter_rows(path: Path, encoding: str) -> Iterable[Dict[str, str]]:
    with path.open("r", newline="", encoding=encoding, errors="replace") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames:
            reader.fieldnames = [name.lstrip("\ufeff") for name in reader.fieldnames]
        for row in reader:
            yield {key.strip(): normalize_cell(value) for key, value in row.items()}


def process_file(input_path: Path, output_path: Path, encoding: str) -> int:
    count = 0
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        for row in iter_rows(input_path, encoding):
            cleaned = build_row(row)
            writer.writerow({key: format_cell(cleaned.get(key)) for key in OUTPUT_FIELDS})
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Limpa e ajusta o CSV ExchangeBets Settled exportado do Betfair."
    )
    parser.add_argument(
        "-i",
        "--input",
        type=Path,
        required=True,
        help="Arquivo CSV original (ex.: 'ExchangeBets_Settled (14-09_14-11).csv').",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Nome do arquivo limpo. Se omitido será criado <input>_limpo.csv.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        help="Encoding de leitura (default: utf-8-sig).",
    )
    args = parser.parse_args()
    input_path = args.input
    if not input_path.exists():
        raise SystemExit(f"Arquivo de entrada não encontrado: {input_path}")
    output_path = args.output or input_path.with_name(f"{input_path.stem}_limpo.csv")
    total_rows = process_file(input_path, output_path, args.encoding)
    print(f"{total_rows} registros limpos salvos em '{output_path}'.")


if __name__ == "__main__":
    main()
