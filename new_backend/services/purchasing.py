import json
import math
import os
import smtplib
import uuid
from datetime import datetime
from email.message import EmailMessage
from html import escape


# =========================================================
# ORDER UNITS
# =========================================================
#
# Stock is tracked in g / ml, but suppliers sell by the kg / litre.
# The order threshold ("10 units") and every quantity shown on a
# purchase order use these larger units.

ORDER_UNITS = {
    "g": ("kg", 1000),
    "ml": ("L", 1000)
}


def order_unit(unit):
    """(label, factor) so that base_quantity = order_quantity * factor."""

    u = str(unit or "").strip()

    return ORDER_UNITS.get(u.lower(), (u or "pcs", 1))


def to_order_quantity(base_quantity, unit):

    label, factor = order_unit(unit)

    return float(base_quantity) / factor, label


def default_order_quantity(base_quantity, unit):
    """Suggested amount rounded up to something a supplier can send:
    0.1 kg / L steps, whole pieces otherwise."""

    quantity, _ = to_order_quantity(base_quantity, unit)
    _, factor = order_unit(unit)

    step = 0.1 if factor > 1 else 1

    return round(math.ceil(quantity / step - 1e-9) * step, 2)


# =========================================================
# ORDER STORE
# =========================================================

OPEN = "sent"
DELIVERED = "delivered"
CANCELLED = "cancelled"


class OrderStore:
    """Purchase orders for one workspace, kept in a JSON file."""

    def __init__(self, path):

        self.path = path

        if os.path.exists(path):
            with open(path, "r") as f:
                self.orders = json.load(f)
        else:
            self.orders = []

    def save(self):

        tmp = self.path + ".tmp"

        with open(tmp, "w") as f:
            json.dump(self.orders, f, indent=2)

        os.replace(tmp, self.path)

    def get(self, order_id):

        for order in self.orders:
            if order["id"] == order_id:
                return order

        return None

    def open_ingredients(self):

        return {
            line["ingredient"]
            for order in self.orders
            if order["status"] == OPEN
            for line in order["lines"]
        }

    def new_id(self):

        return "PO-" + datetime.now().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:4].upper()

    def add(self, order):

        self.orders.append(order)
        self.save()

    def newest_first(self):

        return sorted(self.orders, key=lambda o: o["created_at"], reverse=True)


# =========================================================
# EMAIL
# =========================================================
#
# SMTP credentials come from environment variables so they never end
# up in the repo. With Gmail: SMTP_USER is the address and
# SMTP_PASSWORD is an App Password (Google account > Security >
# App passwords), not the normal password.

class EmailNotConfigured(Exception):
    pass


def smtp_config():

    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()

    if not user or not password:
        raise EmailNotConfigured(
            "Email is not set up on the server. Set SMTP_USER and "
            "SMTP_PASSWORD (and SMTP_HOST / SMTP_PORT if not using Gmail) "
            "before starting the backend."
        )

    return {
        "host": os.environ.get("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.environ.get("SMTP_PORT", "587")),
        "user": user,
        "password": password,
        "sender": os.environ.get("SMTP_FROM", user)
    }


def _format_quantity(line):

    return f"{line['order_quantity']:g} {line['order_unit']}"


def build_order_email(order, restaurant_name, sender, reply_to=None):

    supplier = order["supplier"]
    urgent = [line for line in order["lines"] if line["critical"]]

    msg = EmailMessage()
    msg["Subject"] = f"Purchase order {order['id']} from {restaurant_name}"
    msg["From"] = f"{restaurant_name} <{sender}>"
    msg["To"] = supplier["email"]

    if reply_to:
        msg["Reply-To"] = reply_to

    greeting = f"Hello {supplier['name']}," if supplier.get("name") else "Hello,"
    created = datetime.fromisoformat(order["created_at"]).strftime("%d %b %Y, %I:%M %p")

    width = max(len(line["ingredient"]) for line in order["lines"])

    text_lines = [
        greeting,
        "",
        f"Please supply the following items for {restaurant_name}.",
        f"Order number: {order['id']}  ({created})",
        ""
    ]

    if urgent:
        text_lines += [
            "Items marked URGENT are almost out of stock. Please deliver them as early as you can.",
            ""
        ]

    for line in order["lines"]:
        flag = "  URGENT" if line["critical"] else ""
        text_lines.append(f"  {line['ingredient']:<{width}}  {_format_quantity(line):>10}{flag}")

    text_lines += [
        "",
        "Please reply to confirm the order and the expected delivery date.",
        "",
        "Thank you,",
        restaurant_name
    ]

    msg.set_content("\n".join(text_lines))

    rows = "".join(
        "<tr>"
        f"<td style='padding:8px 12px;border-bottom:1px solid #ddd'>{escape(line['ingredient'])}</td>"
        f"<td style='padding:8px 12px;border-bottom:1px solid #ddd;text-align:right'><b>{escape(_format_quantity(line))}</b></td>"
        "<td style='padding:8px 12px;border-bottom:1px solid #ddd'>"
        + ("<span style='background:#c0392b;color:#fff;border-radius:4px;padding:2px 6px;font-size:11px'>URGENT</span>" if line["critical"] else "")
        + "</td></tr>"
        for line in order["lines"]
    )

    urgent_note = (
        "<p style='color:#c0392b'><b>Items marked URGENT are almost out of stock. "
        "Please deliver them as early as you can.</b></p>"
        if urgent else ""
    )

    msg.add_alternative(f"""\
<html><body style="font-family:Arial,sans-serif;color:#222">
<p>{escape(greeting)}</p>
<p>Please supply the following items for <b>{escape(restaurant_name)}</b>.<br>
Order number: <b>{escape(order['id'])}</b> ({escape(created)})</p>
{urgent_note}
<table style="border-collapse:collapse;min-width:360px">
<tr style="background:#f3f3f3"><th style="padding:8px 12px;text-align:left">Item</th>
<th style="padding:8px 12px;text-align:right">Quantity</th><th></th></tr>
{rows}
</table>
<p>Please reply to confirm the order and the expected delivery date.</p>
<p>Thank you,<br>{escape(restaurant_name)}</p>
</body></html>
""", subtype="html")

    return msg


def send_order_email(order, restaurant_name, reply_to=None):

    config = smtp_config()

    msg = build_order_email(order, restaurant_name, config["sender"], reply_to)

    with smtplib.SMTP(config["host"], config["port"], timeout=20) as smtp:
        smtp.starttls()
        smtp.login(config["user"], config["password"])
        smtp.send_message(msg)
