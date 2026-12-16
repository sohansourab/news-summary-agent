import logging
import os
import tempfile
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from app.bot.formatter import chunk_message
from app.core.config import get_settings
from app.repositories.storage import StorageRepository
from app.services.extractor import extract_pdf, extract_url
from app.services.summarizer import SummarizerService

logger = logging.getLogger("news_summary_agent.bot")
MAX_PDF_BYTES = 20 * 1024 * 1024


class BotHandlers:
    def __init__(self, storage: StorageRepository, summarizer: SummarizerService) -> None:
        self.storage = storage
        self.summarizer = summarizer

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            "<b>Research &amp; Tech Digest Bot</b>\n\n"
            "• Send a <b>PDF paper</b> (up to 20 MB, with an optional caption like <i>tech summary</i>) or paste any <b>article URL</b>.\n"
            "• Reply with any text afterward to ask <b>follow-up questions</b> about your last document.\n"
            "• Use /status to check your active cached document.",
            parse_mode=ParseMode.HTML,
        )

    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        cached = await self.storage.get_user_doc(update.effective_user.id)
        if not cached:
            await update.message.reply_text("No active document cached. Send a PDF or article URL first.")
            return
        title, content = cached
        await update.message.reply_text(
            f"<b>Active Context:</b> <code>{title}</code> ({len(content):,} chars)\n"
            "Send any message to ask a question about it.",
            parse_mode=ParseMode.HTML,
        )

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

            for part in chunk_message(summary):
                await update.message.reply_text(part, parse_mode=ParseMode.HTML)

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

            for part in chunk_message(summary):
                await update.message.reply_text(part, parse_mode=ParseMode.HTML)

            logger.info(f"Summarized URL '{url}' for user={user_id} | remaining={remaining}")
        except Exception as exc:
            logger.exception(f"URL processing error for user={user_id}")
            await status_msg.edit_text(f"Error processing URL: {exc}")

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
            for part in chunk_message(answer):
                await update.message.reply_text(part, parse_mode=ParseMode.HTML)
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
    app.add_handler(CommandHandler("status", handlers.status))
    app.add_handler(MessageHandler(filters.Document.PDF, handlers.handle_pdf))
    app.add_handler(MessageHandler(filters.TEXT & filters.Regex(r"^https?://\S+"), handlers.handle_url))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.handle_followup))
    return app
