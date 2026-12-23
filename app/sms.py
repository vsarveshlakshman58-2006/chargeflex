"""SMS OTP sender for production (CF_DEV_MODE=0).

Supports three providers via environment variables (no extra packages needed, uses httpx):
  - fast2sms : CF_SMS_PROVIDER=fast2sms, CF_FAST2SMS_API_KEY
  - msg91    : CF_SMS_PROVIDER=msg91, CF_MSG91_AUTH_KEY, CF_MSG91_TEMPLATE_ID
  - twilio   : CF_SMS_PROVIDER=twilio, CF_TWILIO_ACCOUNT_SID, CF_TWILIO_AUTH_TOKEN, CF_TWILIO_FROM_NUMBER
"""
import logging

import httpx

from . import config

log = logging.getLogger("chargeflex.sms")


class SmsError(RuntimeError):
    """Raised when SMS OTP cannot be configured or sent."""


def is_configured() -> bool:
    p = config.SMS_PROVIDER
    if p == "twilio":
        return bool(config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN and config.TWILIO_FROM_NUMBER)
    if p == "msg91":
        return bool(config.MSG91_AUTH_KEY and config.MSG91_TEMPLATE_ID)
    if p == "fast2sms":
        return bool(config.FAST2SMS_API_KEY)
    return False


def send_otp(phone: str, code: str) -> None:
    """Send a 6-digit OTP to a 10-digit mobile number. Raises SmsError on failure."""
    provider = config.SMS_PROVIDER
    if not provider:
        raise SmsError("SMS provider is not configured (set CF_SMS_PROVIDER or keep CF_DEV_MODE=1).")
    if not is_configured():
        raise SmsError(f"SMS provider '{provider}' is missing required credentials.")

    try:
        if provider == "twilio":
            to = f"+{config.SMS_COUNTRY_CODE}{phone}"
            url = f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json"
            r = httpx.post(
                url,
                auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
                data={
                    "From": config.TWILIO_FROM_NUMBER,
                    "To": to,
                    "Body": f"Your ChargeFlex login code is {code}. Valid for 5 minutes.",
                },
                timeout=15,
            )
            if r.status_code >= 400:
                log.error("Twilio error %s: %s", r.status_code, r.text)
                raise SmsError("Failed to send OTP via Twilio.")
            return

        if provider == "msg91":
            mobile = f"{config.SMS_COUNTRY_CODE}{phone}"
            r = httpx.post(
                "https://control.msg91.com/api/v5/otp",
                params={"template_id": config.MSG91_TEMPLATE_ID, "mobile": mobile, "otp": code},
                headers={"authkey": config.MSG91_AUTH_KEY, "Content-Type": "application/json"},
                json={},
                timeout=15,
            )
            if r.status_code >= 400:
                log.error("MSG91 error %s: %s", r.status_code, r.text)
                raise SmsError("Failed to send OTP via MSG91.")
            return

        if provider == "fast2sms":
            r = httpx.post(
                "https://www.fast2sms.com/dev/bulkV2",
                headers={"authorization": config.FAST2SMS_API_KEY, "Content-Type": "application/json"},
                json={"route": "otp", "variables_values": code, "numbers": phone},
                timeout=15,
            )
            if r.status_code >= 400:
                log.error("Fast2SMS error %s: %s", r.status_code, r.text)
                raise SmsError("Failed to send OTP via Fast2SMS.")
            data = r.json() if "json" in r.headers.get("content-type", "") else {}
            if data.get("return") is False:
                log.error("Fast2SMS rejected: %s", data)
                raise SmsError("Fast2SMS rejected the OTP request.")
            return

        raise SmsError(f"Unknown SMS provider '{provider}'. Use twilio, msg91, or fast2sms.")
    except SmsError:
        raise
    except httpx.HTTPError as e:
        log.error("SMS HTTP error (%s): %s", provider, e)
        raise SmsError("Could not reach the SMS service. Please try again.") from e
