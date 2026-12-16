import logging
import os
import tempfile
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.bot.formatter import chunk_message
from app.core.config import get_settings
from app.repositories.storage import StorageRepository
from app.services.extractor import extract_pdf, extract_url
from app.services.summarizer import SummarizerService

logger = logging.getLogger("news_summary_agent.bot")
MAX_PDF_BYTES = 20 * 1024 * 1024

ACTION_PROMPTS: dict[str, tuple[str, str]] = {
    "tldr": (
        "Generating 3-bullet TL;DR...",
        "Give an ultra-concise 3-bullet TL;DR of this document. Each bullet max 15 words.",
    ),
    "deep": (
        "Writing deep technical breakdown...",
        "Provide a deep technical breakdown covering methodology, architecture/math details, "
        "limitations, and benchmark comparisons from this document.",
    ),
    "takeaways": (
        "Extracting actionable takeaways...",
        "List the top 5 practical, real-world takeaways or engineering lessons from this document.",
    ),
    "questions": (
        "Generating follow-up questions...",
        "Suggest 3 sharp follow-up questions a researcher or engineer should ask about this document, "
        "along with a 1-sentence answer for each.",
    ),
}


def summary_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("⚡ 3-Bullet TL;DR", callback_data="action:tldr"),
                InlineKeyboardButton("🔬 Deep Dive", callback_data="action:deep"),
            ],
            [
                InlineKeyboardButton("💡 Takeaways", callback_data="action:takeaways"),
                InlineKeyboardButton("❓ Smart Q&A", callback_data="action:questions"),
            ],
        ]
    )


def welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📊 Check Status & Quota", callback_data="nav:status"),
                InlineKeyboardButton("📖 How to Use", callback_data="nav:help"),
            ]
        ]
    )


class BotHandlers:
    def __init__(self, storage: StorageRepository, summarizer: SummarizerService) -> None:
        self.storage = storage
        self.summarizer = summarizer

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            "<b>Research &amp; Tech Digest Bot</b>\n\n"
            "Drop a <b>PDF paper</b> (up to 20 MB) or paste any <b>article URL</b> to get structured mobile notes.\n\n"
            "<b>Pro Tips:</b>\n"
            "• Add a caption like <i>tech bites only</i> when uploading a multi-topic PDF.\n"
            "• Tap the buttons below any summary for instant deep dives or TL;DRs.\n"
            "• Reply with any question to chat directly with your last document.",
            parse_mode=ParseMode.HTML,
            reply_markup=welcome_keyboard(),
        )

    async def help_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            "<b>Available Commands &amp; Workflows</b>\n\n"
            "• <b>Send PDF / Link:</b> Summarizes automatically\n"
            "• /tldr — Ultra-short 3-bullet version of active doc\n"
            "• /deep — Detailed technical &amp; methodology breakdown\n"
            "• /status — Check active cached doc &amp; daily quota\n"
            "• /clear — Wipe cached document from memory\n"
            "• <b>Any text message:</b> Ask a follow-up question about your active doc",
            parse_mode=ParseMode.HTML,
        )

    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        user_id = update.effective_user.id
        remaining = await self.storage.get_remaining_quota(user_id)
        quota_str = "Unlimited (Admin)" if remaining >= 9999 else f"{remaining} summaries left today"
        cached = await self.storage.get_user_doc(user_id)

        if not cached:
            await update.message.reply_text(
                f"<b>Quota:</b> {quota_str}\n"
                "<b>Active Context:</b> None (send a PDF or URL first).",
                parse_mode=ParseMode.HTML,
            )
            return

        title, content = cached
        await update.message.reply_text(
            f"<b>Quota:</b> {quota_str}\n"
            f"<b>Active Context:</b> <code>{title}</code> ({len(content):,} chars)\n"
            "Use /tldr, /deep, or reply with any question.",
            parse_mode=ParseMode.HTML,
            reply_markup=summary_keyboard(),
        )

    async def clear_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        await self.storage.clear_user_doc(update.effective_user.id)
        await update.message.reply_text("Cleared your cached document context.")

    async def _run_preset_action(self, user_id: int, action_key: str, reply_target) -> None:
        cached = await self.storage.get_user_doc(user_id)
        if not cached:
            await reply_target.reply_text("No active document cached. Send a PDF or article URL first.")
            return

        status_label, prompt = ACTION_PROMPTS[action_key]
        title, doc_text = cached
        status_msg = await reply_target.reply_text(f"{status_label} (<i>{title}</i>)", parse_mode=ParseMode.HTML)

        try:
            answer = await self.summarizer.answer_followup(doc_text, prompt)
            await status_msg.delete()
            parts = chunk_message(answer)
            for idx, part in enumerate(parts):
                kb = summary_keyboard() if idx == len(parts) - 1 else None
                await reply_target.reply_text(part, parse_mode=ParseMode.HTML, reply_markup=kb)
        except Exception as exc:
            logger.exception(f"Preset action '{action_key}' failed for user={user_id}")
            await status_msg.edit_text(f"Error generating view: {exc}")

    async def tldr_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message and update.effective_user:
            await self._run_preset_action(update.effective_user.id, "tldr", update.message)

    async def deep_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message and update.effective_user:
            await self._run_preset_action(update.effective_user.id, "deep", update.message)

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.data or not query.from_user:
            return
        await query.answer()

        user_id = query.from_user.id
        if query.data == "nav:help" and query.message:
            await query.message.reply_text(
                "<b>Quick Guide:</b>\n"
                "1. Forward any research PDF or paste a tech blog URL.\n"
                "2. Tap <b>⚡ 3-Bullet TL;DR</b> or <b>🔬 Deep Dive</b> to switch detail levels.\n"
                "3. Type any question directly in chat to query the document.",
                parse_mode=ParseMode.HTML,
            )
            return

        if query.data == "nav:status" and query.message:
            remaining = await self.storage.get_remaining_quota(user_id)
            quota_str = "Unlimited (Admin)" if remaining >= 9999 else f"{remaining} summaries left today"
            cached = await self.storage.get_user_doc(user_id)
            doc_str = f"<code>{cached[0]}</code>" if cached else "None"
            await query.message.reply_text(
                f"<b>Quota:</b> {quota_str}\n<b>Active Document:</b> {doc_str}",
                parse_mode=ParseMode.HTML,
            )
            return

        if query.data.startswith("action:") and query.message:
            action_key = query.data.split(":", 1)[1]
            if action_key in ACTION_PROMPTS:
                await self._run_preset_action(user_id, action_key, query.message)

    async def handle_pdf(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.message.document or not update.effective_user:
            return

        user_id = update.effective_user.id
        doc = update.message.document
        filename = doc.file_name or "uploaded_paper.pdf"
        caption = update.message.caption

        if doc.file_size and doc.file_size > MAX_PDF_BYTES:
            await update.message.reply_text("File exceeds Telegram's 20 MB download limit.")
            return

        allowed, remaining = await self.storage.check_and_increment_quota(user_id)
        if not allowed:
            await update.message.reply_text("Daily summary limit reached. Try again tomorrow.")
            return

        status_msg = await update.message.reply_text("Downloading and reading PDF...")
        await update.message.chat.send_action(ChatAction.TYPING)

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            tg_file = await doc.get_file()
            await tg_file.download_to_drive(tmp_path)

            raw_text = await extract_pdf(tmp_path)
            if not raw_text:
                await status_msg.edit_text("No extractable text found (this PDF may be a scanned image).")
                return

            await self.storage.save_user_doc(user_id, filename, raw_text)
            await status_msg.edit_text("Distilling notes...")
            summary = await self.summarizer.summarize(raw_text, focus_instruction=caption)
            await status_msg.delete()

            parts = chunk_message(summary)
            for idx, part in enumerate(parts):
                kb = summary_keyboard() if idx == len(parts) - 1 else None
                await update.message.reply_text(part, parse_mode=ParseMode.HTML, reply_markup=kb)

            logger.info(f"Summarized PDF '{filename}' for user={user_id} | remaining={remaining}")
        except Exception as exc:
            logger.exception(f"PDF processing error for user={user_id}")
            await status_msg.edit_text(f"Error processing PDF: {exc}")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    async def handle_url(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.message.text or not update.effective_user:
            return

        user_id = update.effective_user.id
        url = update.message.text.strip().split()[0]

        allowed, remaining = await self.storage.check_and_increment_quota(user_id)
        if not allowed:
            await update.message.reply_text("Daily summary limit reached. Try again tomorrow.")
            return

        status_msg = await update.message.reply_text("Fetching article...")
        await update.message.chat.send_action(ChatAction.TYPING)

        try:
            raw_text = await extract_url(url)
            await self.storage.save_user_doc(user_id, url, raw_text)

            await status_msg.edit_text("Distilling article notes...")
            summary = await self.summarizer.summarize(raw_text)
            await status_msg.delete()

            parts = chunk_message(summary)
            for idx, part in enumerate(parts):
                kb = summary_keyboard() if idx == len(parts) - 1 else None
                await update.message.reply_text(part, parse_mode=ParseMode.HTML, reply_markup=kb)

            logger.info(f"Summarized URL '{url}' for user={user_id} | remaining={remaining}")
        except Exception as exc:
            logger.exception(f"URL processing error for user={user_id}")
            await status_msg.edit_text(
                f"<b>Could not read that link:</b> {exc}\n\n"
                "<b>What to send instead:</b>\n"
                "• Upload the <b>.pdf file</b> directly using the paperclip icon (up to 20 MB)\n"
                "• Paste a public article URL or direct <code>arxiv.org/pdf/...</code> link",
                parse_mode=ParseMode.HTML,
            )

    async def handle_followup(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.message.text or not update.effective_user:
            return

        user_id = update.effective_user.id
        cached = await self.storage.get_user_doc(user_id)
        if not cached:
            await update.message.reply_text("Send a PDF paper or article link first, then ask follow-up questions.")
            return

        title, doc_text = cached
        status_msg = await update.message.reply_text(f"Checking <i>{title}</i>...", parse_mode=ParseMode.HTML)
        await update.message.chat.send_action(ChatAction.TYPING)

        try:
            answer = await self.summarizer.answer_followup(doc_text, update.message.text)
            await status_msg.delete()
            parts = chunk_message(answer)
            for idx, part in enumerate(parts):
                kb = summary_keyboard() if idx == len(parts) - 1 else None
                await update.message.reply_text(part, parse_mode=ParseMode.HTML, reply_markup=kb)
        except Exception as exc:
            logger.exception(f"Follow-up error for user={user_id}")
            await status_msg.edit_text(f"Error answering question: {exc}")


def build_telegram_app(
    storage: StorageRepository,
    summarizer: SummarizerService,
    use_webhook: bool = True,
) -> Application:
    settings = get_settings()
    builder = Application.builder().token(settings.TELEGRAM_BOT_TOKEN)
    if use_webhook:
        builder = builder.updater(None)

    app = builder.build()
    handlers = BotHandlers(storage=storage, summarizer=summarizer)

    app.add_handler(CommandHandler("start", handlers.start))
    app.add_handler(CommandHandler("help", handlers.help_cmd))
    app.add_handler(CommandHandler("status", handlers.status))
    app.add_handler(CommandHandler("clear", handlers.clear_cmd))
    app.add_handler(CommandHandler("tldr", handlers.tldr_cmd))
    app.add_handler(CommandHandler("deep", handlers.deep_cmd))
    app.add_handler(CallbackQueryHandler(handlers.handle_callback))
    app.add_handler(MessageHandler(filters.Document.PDF, handlers.handle_pdf))
    app.add_handler(MessageHandler(filters.TEXT & filters.Regex(r"^https?://\S+"), handlers.handle_url))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.handle_followup))
    return app
