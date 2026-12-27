"""Domain-specific exceptions.

Each exception maps cleanly to a user-facing error code. The API layer
translates these into error messages in the reader's language: each message has
a text in every answer language (``app.core.models.Language``), some in Russian
too, for the UI.
"""

from __future__ import annotations

_USER_MESSAGES: dict[str, dict[str, str]] = {
    "authentication_error": {
        "bg": "Невалиден достъп. Моля, влезте отново в профила си.",
        "en": "Authentication failed. Please sign in again.",
        "de": "Anmeldung fehlgeschlagen. Bitte melden Sie sich erneut an.",
        "es": "No se ha podido iniciar sesión. Vuelva a iniciar sesión, por favor.",
        "ru": "Не удалось выполнить вход. Пожалуйста, войдите снова.",
    },
    "profile_forbidden": {
        "bg": (
            "Нямате достъп до този асистент. "
            "Моля, изберете друг асистент или се свържете с администратора."
        ),
        "en": (
            "You do not have access to this assistant. "
            "Please choose another assistant or contact the administrator."
        ),
        "de": (
            "Sie haben keinen Zugriff auf diesen Assistenten. "
            "Bitte wählen Sie einen anderen Assistenten oder wenden Sie sich an den Administrator."
        ),
        "es": (
            "No tiene acceso a este asistente. "
            "Elija otro asistente o póngase en contacto con el administrador."
        ),
        "ru": (
            "У вас нет доступа к этому ассистенту. "
            "Пожалуйста, выберите другого ассистента или обратитесь к администратору."
        ),
    },
    "quota_exceeded": {
        "bg": "Достигнахте дневния лимит на запитвания. Моля, опитайте отново утре.",
        "en": "You have reached your daily request limit. Please try again tomorrow.",
        "de": (
            "Sie haben Ihr tägliches Anfragelimit erreicht. "
            "Bitte versuchen Sie es morgen erneut."
        ),
        "es": "Ha alcanzado su límite diario de solicitudes. Vuelva a intentarlo mañana.",
        "ru": "Вы исчерпали дневной лимит запросов. Пожалуйста, попробуйте завтра.",
    },
    "rate_limit": {
        "bg": "Твърде много запитвания. Моля, изчакайте малко и опитайте отново.",
        "en": "Too many requests. Please wait a moment and try again.",
        "de": "Zu viele Anfragen. Bitte warten Sie einen Moment und versuchen Sie es erneut.",
        "es": "Demasiadas solicitudes. Espere un momento y vuelva a intentarlo.",
        "ru": "Слишком много запросов. Пожалуйста, подождите немного и попробуйте снова.",
    },
    "upstream_error": {
        "bg": "Възникна временен проблем. Моля, опитайте отново след няколко секунди.",
        "en": "A temporary issue occurred. Please try again in a few seconds.",
        "de": (
            "Ein vorübergehendes Problem ist aufgetreten. "
            "Bitte versuchen Sie es in ein paar Sekunden erneut."
        ),
        "es": "Se ha producido un problema temporal. Vuelva a intentarlo en unos segundos.",
        "ru": "Произошла временная ошибка. Пожалуйста, повторите попытку через несколько секунд.",
    },
    "agent_disabled": {
        "bg": "Този асистент е изключен от администратора. Моля, опитайте отново по-късно.",
        "en": "This assistant has been switched off by the administrator. Please try again later.",
        "de": (
            "Dieser Assistent wurde vom Administrator ausgeschaltet. "
            "Bitte versuchen Sie es später erneut."
        ),
        "es": "El administrador ha desactivado este asistente. Vuelva a intentarlo más tarde.",
        "ru": "Этот ассистент отключён администратором. Пожалуйста, попробуйте позже.",
    },
    "empty_response": {
        "bg": (
            "Моделът не върна отговор. Това може да се случи с някои модели "
            "(напр. „разсъждаващи“ модели). Моля, опитайте отново или изберете друг модел."
        ),
        "en": (
            "The model returned no answer. This can happen with some models "
            "(e.g. reasoning models). Please try again or select a different model."
        ),
        "de": (
            "Das Modell hat keine Antwort geliefert. Das kann bei manchen Modellen vorkommen "
            "(z. B. bei Reasoning-Modellen). Bitte versuchen Sie es erneut oder wählen Sie ein "
            "anderes Modell."
        ),
        "es": (
            "El modelo no ha devuelto ninguna respuesta. Puede ocurrir con algunos modelos "
            "(p. ej., los de razonamiento). Vuelva a intentarlo o elija otro modelo."
        ),
    },
}

# A question in a language the agent does not answer in: the message names those it does.
_UNSUPPORTED_LANGUAGE = {
    "bg": "Асистентът поддържа въпроси само на {languages} език.",
    "en": "This assistant supports questions in {languages} only.",
    "de": "Dieser Assistent beantwortet nur Fragen auf {languages}.",
    "es": "Este asistente solo responde preguntas en {languages}.",
}
_LANGUAGE_NAMES = {
    "bg": {"bg": "български", "en": "английски", "de": "немски", "es": "испански"},
    "en": {"bg": "Bulgarian", "en": "English", "de": "German", "es": "Spanish"},
    "de": {"bg": "Bulgarisch", "en": "Englisch", "de": "Deutsch", "es": "Spanisch"},
    "es": {"bg": "búlgaro", "en": "inglés", "de": "alemán", "es": "español"},
}
_OR = {"bg": "или", "en": "or", "de": "oder", "es": "o"}

# Profile-scoped messages: the agent's own scope phrase (the topic-guard node's
# ``scope_phrase_*`` config) is filled into the off-topic message; an agent without
# one gets the domain-neutral wording.
_OFF_TOPIC = {
    "bg": (
        "Асистентът отговаря само на въпроси, свързани с **{scope}**. "
        "Моля, задайте въпрос по тази тема."
    ),
    "en": (
        "This assistant only answers questions about **{scope}**. "
        "Please ask a question on that topic."
    ),
    # The phrase stands on its own here, so it needs no case ("das …", not "dem …").
    "de": (
        "Dieser Assistent beantwortet nur Fragen zu diesem Thema: **{scope}**. "
        "Bitte stellen Sie eine Frage dazu."
    ),
    "es": (
        "Este asistente solo responde preguntas sobre **{scope}**. "
        "Haga una pregunta sobre ese tema."
    ),
}
# No scope phrase configured for the agent.
_OFF_TOPIC_GENERIC = {
    "bg": (
        "Въпросът е извън тематичната област на асистента. "
        "Моля, задайте въпрос по неговата тема."
    ),
    "en": (
        "This question is outside the assistant's subject area. "
        "Please ask a question on its topic."
    ),
    "de": (
        "Diese Frage liegt außerhalb des Themengebiets des Assistenten. "
        "Bitte stellen Sie eine Frage zu seinem Thema."
    ),
    "es": (
        "Esta pregunta queda fuera del área temática del asistente. "
        "Haga una pregunta sobre su tema."
    ),
}

_FORBIDDEN_GENERIC = {
    "bg": (
        "Асистентът **не може да помогне** с искания, свързани с "
        "измами, деклариране на неверни данни, заобикаляне на закона "
        "или друго незаконно действие. "
        "Ако имате въпроси относно законосъобразни действия по темата, "
        "с удоволствие ще помогна."
    ),
    "en": (
        "This assistant **cannot help** with requests involving "
        "fraud, false declarations, circumventing the law, "
        "or any other illegal activity. "
        "If you have questions about lawful options on this topic, I am happy to assist."
    ),
    "de": (
        "Dieser Assistent **kann nicht helfen** bei Anfragen zu "
        "Betrug, falschen Angaben, der Umgehung von Gesetzen "
        "oder anderen rechtswidrigen Handlungen. "
        "Bei Fragen zu rechtmäßigen Möglichkeiten in diesem Themengebiet helfe ich gern."
    ),
    "es": (
        "Este asistente **no puede ayudar** con solicitudes relacionadas con "
        "fraude, declaraciones falsas, la elusión de la ley "
        "o cualquier otra actividad ilegal. "
        "Si tiene preguntas sobre opciones legales en este tema, le ayudaré con gusto."
    ),
}

_FALLBACK = {
    "bg": "Възникна грешка. Моля, опитайте отново.",
    "en": "An error occurred. Please try again.",
    "de": "Es ist ein Fehler aufgetreten. Bitte versuchen Sie es erneut.",
    "es": "Se ha producido un error. Vuelva a intentarlo.",
}


def _pick(payload: dict[str, str], lang: str) -> str:
    # Some messages have the chat languages only; any other caller (a RU UI) gets the
    # platform's default language, then English.
    from app.core.i18n import default_language

    return payload.get(lang) or payload.get(default_language().value) or payload["en"]


def _answered_in(profile, lang: str) -> str:
    """The languages the agent answers in, by name in ``lang``: "**English** or **German**"."""
    from app.core.i18n import enabled_codes

    enabled = enabled_codes()
    own = [code for code in getattr(profile, "languages", None) or () if code in enabled]
    names = [f"**{_pick(_LANGUAGE_NAMES, lang)[code]}**" for code in own or enabled]
    last = f" {_pick(_OR, lang)} ".join(names[-2:])
    return ", ".join([*names[:-2], last])


def user_message_md(code: str, language=None, profile=None) -> str:
    """Return a user-facing Markdown error message in the requested language.

    `language` can be a Language enum value, any object with a `.value` str
    attribute, or a plain code string (``"de"``).  Defaults to the platform's
    default language (``PLATFORM_DEFAULT_LANGUAGE``) when language is unknown.

    `profile` (a ``ProfileContext``, or anything with its ``scope_phrase_*`` and
    ``languages``) scopes the ``off_topic`` wording to that agent's subject; without
    a scope phrase the domain-neutral wording is used. It also gives
    ``unsupported_language`` the languages to name: the agent's, else the platform's.
    """
    from app.core.i18n import default_language

    lang = getattr(language, "value", language) or default_language().value
    if code == "off_topic":
        # Scope phrase: the agent's own config (agent-editor topic-guard node),
        # else the generic wording.
        own = {
            k: v
            for k in _OFF_TOPIC
            if (v := (getattr(profile, f"scope_phrase_{k}", "") or "").strip())
        }
        for k, other in (("bg", "en"), ("en", "bg")):  # one of the two given → use it for both
            if k not in own and other in own:
                own[k] = own[other]
        lang = lang if lang in _OFF_TOPIC else default_language().value
        # Another language without a phrase of its own gets the neutral wording: a German
        # sentence around an English phrase reads like a mistake.
        if lang not in own:
            return _pick(_OFF_TOPIC_GENERIC, lang)
        return _OFF_TOPIC[lang].format(scope=own[lang])
    if code == "unsupported_language":
        return _pick(_UNSUPPORTED_LANGUAGE, lang).format(languages=_answered_in(profile, lang))
    if code == "forbidden_request":
        return _pick(_FORBIDDEN_GENERIC, lang)
    return _pick(_USER_MESSAGES.get(code, _FALLBACK), lang)


class AgentError(Exception):
    """Base exception. All app errors inherit from this."""

    code: str = "agent_error"
    http_status: int = 500

    def __init__(self, message: str = "", **context):
        super().__init__(message)
        self.context = context


class AuthenticationError(AgentError):
    code = "authentication_error"
    http_status = 401


class UnsupportedLanguageError(AgentError):
    code = "unsupported_language"
    http_status = 400


class OffTopicError(AgentError):
    code = "off_topic"
    http_status = 400


class ForbiddenRequestError(AgentError):
    code = "forbidden_request"
    http_status = 403


class QuotaExceededError(AgentError):
    code = "quota_exceeded"
    http_status = 429


class RateLimitError(AgentError):
    code = "rate_limit"
    http_status = 429


class UpstreamError(AgentError):
    """An LLM call through the gateway failed.

    A plain ``UpstreamError`` (a 429, a 5xx, a lost connection) is safe to send
    again; the subclasses below are not. Every retry layer — the shared client's
    tenacity, ``_open_stream`` and the improvement loop's backoff — asks
    ``retryable`` and nothing else. ``retry_after`` carries the gateway's
    ``Retry-After`` (seconds) when it gave one.
    """

    code = "upstream_error"
    http_status = 502
    retryable = True

    def __init__(self, message: str = "", *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class UpstreamTimeoutError(UpstreamError):
    """An LLM request timed out: on the client's clock, or the gateway's (its 504
    ``upstream_timeout``, also as a mid-stream error event).

    The provider does not stop generating when the client hangs up: the answer
    is finished and billed anyway. So a timed-out request is NEVER retried — by
    the shared client, by the improvement loop, or by the gateway (the client
    sends ``x-gw-retries: 1``) — a retry would pay for a second copy of an answer
    nobody received. Same user-facing code and status as its parent.
    """

    retryable = False


class UpstreamQuotaError(UpstreamError):
    """The gateway refused the call for budget: a limit is used up (402
    ``quota_exceeded``, e.g. a worker key's spend cap) or the provider account
    is out of credit (402 ``upstream_quota_exhausted``). Sending it again
    changes nothing until the window resets, so it is not retried."""

    retryable = False


class UpstreamRequestError(UpstreamError):
    """The gateway refused the request itself (a 4xx other than 402/429: an
    unknown or revoked key, a model this key may not use, a malformed request).
    The same request fails the same way again, so it is not retried."""

    retryable = False


class AgentDisabledError(UpstreamRequestError):
    """The gateway refused the call because its agent is switched off (the console's kill
    switch, an agent's ``status: disabled``; runbook §21.3): a 403 whose code is
    ``agent_disabled``, or, from a gateway that predates that code, ``not_allowed`` saying
    "the agent <name> is disabled". Never retried, and never sent again as another agent:
    the switch is the administrator's decision. 503, with its own message to the user."""

    code = "agent_disabled"
    http_status = 503


class IdentityUnavailableError(AgentError):
    """pacod-id could not be asked (its keys, an introspection, or a copy of its feed too
    old for an admin decision): 503, not 401 — the caller's token may well be fine."""

    code = "identity_unavailable"
    http_status = 503


class ConfigurationError(AgentError):
    code = "configuration_error"
    http_status = 500
