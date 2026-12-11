# Thunderbird Appointment

Invite others to grab times on your calendar. Choose a date. Make appointments as easy as it gets.

## Screenshots

The bookers page for attendees and the calendar for subscribers:

<img width="49%" alt="Thunderbird Appointment Bookers Page" src="docs/screenshots/appointment_bookers_page.png" /> <img width="49%" alt="Thunderbird Appointment Calendar" src="docs/screenshots/appointment_calendar.png" />

Availability setup, managing bookings and general settings:

<img width="32%" alt="Thunderbird Appointment Availability" src="docs/screenshots/appointment_availability.png" /> <img width="32%" alt="Thunderbird Appointment Bookings" src="docs/screenshots/appointment_bookings.png" /> <img width="32%" alt="Thunderbird Appointment Settings" src="docs/screenshots/appointment_settings.png" />

## Feedback and Support

If you'd like to give feedback or need support, please see our [Topicbox](https://thunderbird.topicbox.com/groups/services).

## Get started

Using Docker is the recommended and for now the only supported method of building and developing Thunderbird Appointment. A detailed technical documentation of the application architecture can be found in the [docs folder](./docs/README.md) (still work-in-progress).

### Installation

1. Get the application files and create your `.env` files from the examples:

   ```bash
   git clone https://github.com/thunderbird/appointment
   cd appointment
   cp backend/.env.example backend/.env
   cp frontend/.env.example frontend/.env
   ```

2. Make sure, that the `backend/.env` file contains `APP_ALLOW_FIRST_TIME_REGISTER=True`. This will enable the creation of your first admin user. If you want to be able to access admin-only pages, add your account's email address to the `APP_ADMIN_ALLOW_LIST` env variable.

3. Build and run the service in docker:

   ```bash
   docker-compose up -d --build
   ```

   This will create and start 5 different containers (backend, frontend, postgres, redis and mailpit).
   - Frontend can be accessed via: <http://localhost:8090>
   - Backend can be accessed via: <http://localhost:5000>
   - The PostgreSQL database will be accessible via `localhost:5435` with username: password set to `tba`: `abcd%efgh`
   - OpenAPI docs can be accessed via: <http://localhost:5000/docs> or <http://localhost:5000/redoc>
   - Mailpit docs can be accessed via: <http://localhost:8026>

4. Check if all containers are running. On first-run the database will initialize, and a first time setup command will be triggered (going forward database migrations will automatically run on `docker-compose up`). Check if the database contains tables, e.g. the `subscriber` table (still empty at this point).

### Authentication

Appointment includes simple password-based authentication. This is meant for developing and testing Appointment, but can also be used when self-hosting the app.

When you access the frontend the first time, you will see a first-time-user login form. Enter the email address you configured in your allow list (see Step 2 in the installation process above) and a password. This login will create the first user (also called 'subscriber' in Appointment) granting you access to the application. Any login attempts with other email addresses after that will check against existing credentials.

> [!NOTE]
> For Thunderbird Services, we use our own OIDC provider [Thunderbird Accounts](https://github.com/thunderbird/thunderbird-accounts). If you're starting fresh with Thunderbird Accounts, please review [the documentations](https://github.com/thunderbird/thunderbird-accounts?tab=readme-ov-file#before-you-begin) setting it up.

## Contributing

Contributions are very welcome. Please lint/format code before creating PRs.

Check out the project's respective readmes:

- [Backend Readme](backend/README.md)
- [Frontend Readme](frontend/README.md)
- [E2E Tests Readme](test/e2e/README.md)

### Deployment

When changes are merged to main, a new [release](https://github.com/thunderbird/appointment/releases/) is cut, and the changes are deployed to [Appointment Staging](https://appointment-stage.tb.pro/).

After you've checked staging and it's ready to push to production, edit the release entry, and press the 'Publish release' button.

## Localization

Authenticated OIDC users inherit a supported language from their Thunderbird Accounts profile. Appointment picks a supported browser language when no supported preference is available and uses English when the browser offers none. The protected approval and denial page uses the signed-in owner's language, including API validation messages. The public booking and cancellation pages use the visitor's browser language. General help uses the signed-in account language when available and the browser language for anonymous visitors. Background notifications use the owner's last known language or the attendee's language captured when they booked.

English source messages live in `frontend/src/locales/en.json` and `backend/src/appointment/l10n/en/`. Translations are maintained in [thundermail-l10n](https://github.com/thunderbird/thundermail-l10n). Each CI run prepares its `main` catalogs once, records the revision in the run summary, and uses those files for the frontend and backend. A local checkout starts with English. To test another language locally, install the frontend and backend dependencies and run this command from the repository root.

```sh
python scripts/prepare-locales.py ../thundermail-l10n
```

Restart the backend and the frontend development server after importing catalogs.
