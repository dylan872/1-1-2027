// Starts every part of the page.

import { startChats } from "./chats.js";
import { startEmail } from "./email.js";
import { startOverview } from "./overview.js";
import { startReminders } from "./reminders.js";
import { startSettings } from "./settings.js";
import { startShell } from "./shell.js";

await startSettings();
startShell();
startOverview();
startChats();
startEmail();
startReminders();
