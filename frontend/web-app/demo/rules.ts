// The checks of a reviewer's values, ported from backend/app/workflows/review.py (normalize_input)
// and validation.py. The same cases test both (demo/rules-cases.json): change them together.
import type { FieldSpec, ValidationRow } from "../src/api/types";

export type Values = Record<string, string | null | undefined>;
export type Outcome = Pick<ValidationRow, "rule_id" | "passed" | "severity" | "message" | "field_name">;

/** An entry the server would refuse. */
export class Refused extends Error {}

const CURRENCIES = ["SEK", "EUR", "USD", "GBP", "NOK", "DKK", "CHF"];
const LIMIT = "1,000,000,000,000";
const LIMIT_DIGITS = 12;
const INVALID_IBAN = "This isn't a valid IBAN, so it can't be approved, even if the document shows it. Either get the "
    + "right one from the supplier, through a contact you already know, and enter it with Correct, or "
    + "reject this field to approve the document without an IBAN.";
const REFERENCE = /^[A-Z0-9][A-Z0-9/-]{3,29}$/;
const LETTER_FOR_DIGIT = new RegExp(
    String.raw`(?<=\d)[OILSBZ](?=\d)|(?<=[/\-])O(?=\d)|^(?:INV|REF|APP|CASE)O(?=\d)`
    + String.raw`|^(?:INV|REF|APP|CASE)(?:[/\-]?\d{4}[/\-])?[ILSBZ](?=\d{3})`, "i");
const DIGIT_FOR_LETTER = new RegExp(
    String.raw`(?<=\p{L}{2})[0158](?=\p{L})|(?<=\p{L})[0158](?=\p{L}{2})`
    + String.raw`|(?<=\p{L}{3})[015](?![\p{L}\p{N}_])|(?<![\p{L}\p{N}_])[05](?=\p{L}{3})`, "u");
const COMPANY_NAMES = ["vendor_name", "party_a", "party_b", "sender"];

const DAY = 86_400_000;

/** The day as a number, or null when there is no such day. */
function day(iso: string | null | undefined): number | null {
    const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? "");
    if (!parts || parts[1] === "0000") return null;
    const time = Date.parse(`${iso}T00:00:00Z`);
    return !Number.isNaN(time) && new Date(time).toISOString().startsWith(iso!) ? time / DAY : null;
}

export function normalizeInput(dataType: string, typed: string): string {
    const value = typed.trim();
    if (!value) throw new Refused("Value must not be empty");
    if (dataType === "date") {
        const iso = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(value);
        const european = /^(\d{1,2})([./])(\d{1,2})\2(\d{4})$/.exec(value);
        const [year, month, dayOfMonth] = iso ? iso.slice(1) : european ? [european[4], european[3], european[1]] : ["", "", ""];
        const date = `${year}-${month.padStart(2, "0")}-${dayOfMonth.padStart(2, "0")}`;
        if (day(date) === null) throw new Refused("Dates must be entered as YYYY-MM-DD");
        return date;
    }
    if (dataType === "money") {
        let amount = value.replace(/\s/g, "");
        if (/^(\d{1,3}(,\d{3})*(\.\d{1,2})?|\d+(\.\d{1,2})?)$/.test(amount)) amount = amount.replaceAll(",", "");
        else if (/^(\d{1,3}(\.\d{3})*(,\d{1,2})?|\d+(,\d{1,2})?)$/.test(amount)) amount = amount.replaceAll(".", "").replace(",", ".");
        else throw new Refused("Amounts must be numeric, e.g. 1234.50");
        const [whole, cents = ""] = amount.split(".");
        const digits = whole.replace(/^0+(?=\d)/, "");
        if (digits.length > LIMIT_DIGITS) throw new Refused(`Amounts must be below ${LIMIT}`);
        return `${digits}.${cents.padEnd(2, "0")}`;
    }
    if (dataType === "iban") return value.replaceAll(" ", "").toUpperCase();
    if (dataType === "sort_code") {
        const digits = value.replace(/[\s-]/g, "");
        if (!/^[0-9]{6}$/.test(digits)) throw new Refused("Sort codes have six digits, e.g. 10-20-30");
        return `${digits.slice(0, 2)}-${digits.slice(2, 4)}-${digits.slice(4)}`;
    }
    if (dataType === "account_number") {
        const digits = value.replace(/\s/g, "");
        if (!/^[0-9]{8}$/.test(digits)) throw new Refused("Account numbers have eight digits; put zeros before a shorter one");
        return digits;
    }
    if (dataType === "currency" || dataType === "reference") return value.toUpperCase();
    return value.replace(/\s+/g, " ");
}

export function ibanIsValid(typed: string): boolean {
    const iban = typed.replaceAll(" ", "").toUpperCase();
    if (!/^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$/.test(iban)) return false;
    let rest = 0;
    for (const character of iban.slice(4) + iban.slice(0, 4)) {
        for (const digit of String(parseInt(character, 36))) rest = (rest * 10 + Number(digit)) % 97;
    }
    return rest === 1;
}

/** `today` as YYYY-MM-DD. */
export function validate(type: string, specs: FieldSpec[], values: Values, today: string): Outcome[] {
    const out: Outcome[] = [];
    const now = day(today)!;
    const add = (rule_id: string, passed: boolean, severity: string, good: string, bad: string, field_name: string) =>
        out.push({ rule_id, passed, severity, message: passed ? good : bad, field_name });

    for (const { name, label, required } of specs) {
        if (required) add("required_field_present", Boolean(values[name]), "error", `${label} is present`, `${label} is missing`, name);
    }
    for (const { name, label, data_type } of specs) {
        const value = values[name];
        if (!value) continue;
        if (data_type === "date") {
            const date = day(value);
            if (date === null) add("date_format", false, "error", "", `${label} is not a valid date`, name);
            else if (date < day("1990-01-01")! || date > now + 3650) add("date_plausible", false, "error", "", `${label} is implausible`, name);
            else add("date_format", true, "error", `${label} is valid`, "", name);
        } else if (data_type === "money") {
            const ok = /^\d+(\.\d+)?$/.test(value) && Number(value) > 0 && value.split(".")[0].replace(/^0+/, "").length <= LIMIT_DIGITS;
            add("amount_positive", ok, "error", `${label} is a positive amount`, `${label} must be more than 0 and less than ${LIMIT}`, name);
        } else if (data_type === "currency") {
            add("currency_supported", CURRENCIES.includes(value.toUpperCase()), "error", "Currency is supported", `Unsupported currency ${value}`, name);
        } else if (data_type === "iban") {
            add("iban_checksum", ibanIsValid(value), "error", "IBAN checksum is valid", INVALID_IBAN, name);
        } else if (data_type === "reference") {
            add("reference_format", REFERENCE.test(value), "warning", "Reference format is valid", "Unexpected reference format", name);
        }
    }
    for (const { name, label, data_type } of specs) {
        const value = values[name];
        if (!value) continue;
        const good = `${label} has no characters that look misread`;
        if (data_type === "reference") {
            add("number_characters", !LETTER_FOR_DIGIT.test(value), "warning", good,
                `${label} has a letter where a digit is more likely, such as O for 0; check it against the page`, name);
        } else if (COMPANY_NAMES.includes(name)) {
            add("name_characters", !DIGIT_FOR_LETTER.test(value), "warning", good,
                `${label} has a digit where a letter is more likely, such as 1 for l; check it against the page`, name);
        }
    }

    const ordered = (rule: string, first: string, second: string, bad: string, equal = true) => {
        const [a, b] = [day(values[first]), day(values[second])];
        if (a !== null && b !== null) add(rule, equal ? b >= a : b > a, "error", "Date order is valid", bad, second);
    };
    const notInFuture = (name: string, label: string) => {
        const date = day(values[name]);
        if (date !== null) add("date_not_in_future", date <= now + 1, "warning", `${label} is not in the future`, `${label} lies in the future`, name);
    };
    if (type === "invoice") {
        ordered("due_after_invoice_date", "invoice_date", "due_date", "Due date precedes invoice date");
        notInFuture("invoice_date", "Invoice date");
    } else if (type === "contract") {
        ordered("end_after_start", "start_date", "end_date", "End date must follow start date", false);
    } else if (type === "application") {
        notInFuture("application_date", "Application date");
    } else if (type === "medical_certificate") {
        ordered("incapacity_order", "incapacity_from", "incapacity_to", "Incapacity end precedes start");
        const [a, b] = [day(values.incapacity_from), day(values.incapacity_to)];
        if (a !== null && b !== null && b >= a) {
            add("incapacity_period_reasonable", b - a <= 365, "warning", "Incapacity period is within one year", "Incapacity period exceeds one year", "incapacity_to");
        }
        notInFuture("issue_date", "Issue date");
    } else if (type === "correspondence") {
        notInFuture("letter_date", "Letter date");
    } else if (type === "receipt") {
        notInFuture("receipt_date", "Receipt date");
    }
    return out;
}
