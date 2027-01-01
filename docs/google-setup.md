# Connect Google (Calendar and Gmail)

If Calendar already works, do only steps 2 and 7.

1. Go to https://console.cloud.google.com and create a project called `aret`.
2. Search for "Google Calendar API" and press **Enable**. Do the same for **Gmail API**.
3. Open **Google Auth platform** and press **Get started**. Enter an app name and your email.
   For a personal Gmail account, choose **External** as the audience.
4. Under **Audience**, add your own Gmail address as a **test user**.
5. Under **Clients**, press **Create client**, choose **Desktop app**, and download the JSON file.
6. Rename it to `google_client.json` and put it in the main aret folder.
7. In aret, open **Settings** and press **Connect Google**. Tick every permission.

Google may warn that the app is not verified. That is expected for your own test app.

- **Gmail** is read-only. aret cannot send, change or delete email.
- **Calendar** access covers a separate calendar called "aret". aret can also see when your main
  calendar is busy, so it avoids taken times, but not what the events are.

`google_client.json` and `google_token.json` are secrets. Git ignores both; do not share them.

## Stop the sign-in expiring every 7 days

While the Google app is in **Testing**, Google ends the sign-in after 7 days. To avoid that:

1. In **Google Auth platform**, open **Audience** and press **Publish app**.
2. In aret, open **Settings** and press **Connect again**.

Google will still say the app is not verified. That is fine for your own use. Until you publish,
connect again shortly before a demo.
