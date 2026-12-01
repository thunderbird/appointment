### Thunderbird Appointment Backend Email Strings

## General

-brand-name = Thunderbird Appointment
-brand-slogan = Plan less, do more.
-brand-sign-up-with-url = Sign up on appointment.day
-brand-sign-up-with-no-url = Sign up on
-brand-footer = You are receiving this email because you signed up on our website for the Thunderbird Appointment Beta.

                Copyright © 2025 MZLA Technologies. All rights reserved.
                MZLA Technologies 149 New Montgomery St., 4th Floor San Francisco, CA 94501 USA

mail-brand-contact-form = contact form
mail-brand-support-hint = Have questions? Thunderbird is here to help. Simply reply to this email for support.
mail-brand-reply-hint = Have questions? Thunderbird is here to help. Get in touch using the { $contact_form_link }.

mail-brand-footer = Thunderbird is part of { $mzla_link }, a wholly owned subsidiary of the not-for-profit Mozilla.org.
mail-brand-footer-privacy = Privacy Policy
mail-brand-footer-legal = Legal
mail-brand-footer-participation = Participation Guidelines
mail-brand-footer-support = Need help? Visit Support

# Variables:
# $duration (String) - Length of minutes the appointment will be
mail-html-time = { $duration } minutes
mail-html-meeting-with = Meeting with:

## Invitation

invite-mail-subject = Booking confirmed from {-brand-name}
invite-mail-plain = {-brand-footer}

# Variables:
# $name (String) - Name of the person who requested the appointment
# $email (String) - Email of the person who requested the appointment
invite-mail-html-heading = Your booking with { $name } ({ $email }) has been requested and CONFIRMED.
invite-mail-html-subheading = An invite is attached to this email.
invite-mail-html-badge = Confirmed
# Variables:
# $meeting_link_url (String) - URL for the meeting link
invite-mail-plain-meeting-link = Join Meeting: { $meeting_link_url }
invite-mail-html-meeting-link = Zoom link

## New Booking

# Variables
# $attendee_name (String) - Name of the person who requested the appointment
new-booking-subject = You have a new confirmed booking with { $name }
# Variables:
# $name (String) - Name of the person who requested the appointment
# $email (String) - Email of the person who requested the appointment
# $date (String) - Date of the Appointment
new-booking-plain = { $name } ({ $email }) has just booked { $date }

                    {-brand-footer}

# Variables:
# $name (String) - Name of the person who requested the appointment
# $email (String) - Email of the person who requested the appointment
# $date (String) - Date of the requested appointment
# $schedule_name (String) - The name of the schedule used to book the appointment
# $duration (String) - Length of minutes the appointment will be
new-booking-html-heading-name = { $name }
new-booking-html-heading-email = ({ $email })
new-booking-html-heading-text = has just booked time in { $schedule_name }:
new-booking-html-time = { $duration } mins

## Confirm Appointment

# Variables
# $name (String) - Name of the person who requested the appointment
confirm-mail-subject = Action Required: Confirm booking request from { $name }
# Variables:
# $name (String) - Name of the person who requested the appointment
# $email (String) - Email of the person who requested the appointment
# $duration (String) - Length of meeting in minutes
# $day (String) - Formatted date string
# $time_range (String) - Formatted time string
# $timezone (String) - Timezone (e.g. UTC, PST, etc...)
# $schedule_name - Name of the schedule the appointment was booked on
# $confirm_url (String) - URL that when clicked will confirm the appointment
# $deny_url (String) - URL that when clicked will deny the appointment
confirm-mail-plain = { $name } ({ $email }) is requesting to book a time slot in: { $schedule_name }

                    { $duration } mins
                    { $time_range } ({ $timezone })
                    { $day }

                    Visit this link to confirm the booking request:
                    { $confirm_url }

                    Or this link if you want to deny it:
                    { $deny_url }

                    {-brand-footer}
# Variables:
# $name (String) - Name of the person who requested the appointment
# $email (String) - Email of the person who requested the appointment
# $schedule_name (String) - The name of the schedule used to book the appointment
confirm-mail-html-heading = { $name } ({ $email }) is requesting to book a time slot in { $schedule_name }.
confirm-mail-html-open-link = Open in Appointment

confirm-mail-html-confirm-action = Confirm
confirm-mail-html-deny-action = Decline

## Cancelled Appointment

cancel-mail-subject = Booking request cancelled
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $owner_email (String) - Email of the person who owns the schedule
cancel-mail-html-heading = The following booking was CANCELLED by { $owner_name } ({ $owner_email }).
cancel-mail-html-badge = Cancelled
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $day (String) - Localized date of the requested appointment
# $time_range (String) - Time range of the requested appointment (e.g. "2:00PM - 2:30PM")
# $timezone (String) - Timezone abbreviation (e.g. "(CET)")
cancel-mail-plain = { $owner_name } cancelled your booking request for { $day } at { $time_range } { $timezone }.
{-brand-footer}

## Rejected Appointment

reject-mail-subject = Booking request declined
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $owner_email (String) - Email of the person who owns the schedule
reject-mail-html-heading = The following booking request was DECLINED by { $owner_name } ({ $owner_email }).
reject-mail-html-badge = Declined
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $day (String) - Localized date of the requested appointment
# $time_range (String) - Time range of the requested appointment (e.g. "2:00PM - 2:30PM")
# $timezone (String) - Timezone abbreviation (e.g. "(CET)")
reject-mail-plain = { $owner_name } denied your booking request for { $day } at { $time_range } { $timezone }.
                    {-brand-footer}

## Pending Appointment

pending-mail-subject = Your booking request is pending approval
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $owner_email (String) - Email of the person who owns the schedule
pending-mail-html-heading = Your booking with { $owner_name } ({ $owner_email }) has been requested and PENDING confirmation.
pending-mail-html-subheading = You will receive another email once that request has been approved or declined.
pending-mail-html-badge = Pending
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $day (String) - Localized date of the requested appointment
# $time_range (String) - Time range of the requested appointment (e.g. "2:00PM - 2:30PM")
# $timezone (String) - Timezone abbreviation (e.g. "(CET)")
pending-mail-plain = { $owner_name } has been notified of your booking request for { $day } at { $time_range } { $timezone }.
                    You will receive another email once that request has been approved or declined.
                    {-brand-footer}

## Modified Appointment

# Variables:
# $owner_name (String) - Name of the person who owns the schedule
modify-mail-subject = Action Required: { $owner_name } modified your booking
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $owner_email (String) - Email of the person who owns the schedule
# $schedule_name (String) - The name of the schedule used to book the appointment
# $old_day (String) - Formatted date string of the original appointment
# $old_time_range (String) - Formatted time string of the original appointment
# $day (String) - Formatted date string of the new appointment
# $time_range (String) - Formatted time string of the new appointment
# $timezone (String) - Timezone (e.g. UTC, PST, etc...)
# $notes (String) - Reason for the modification, given by the owner
# $confirm_url (String) - URL that when clicked will confirm the new time
# $cancel_url (String) - URL that when clicked will cancel the booking
modify-mail-plain = { $owner_name } ({ $owner_email }) modified your booking in: { $schedule_name }

                    Previous time: { $old_day } { $old_time_range } { $timezone }
                    New time: { $day } { $time_range } { $timezone }

                    Reason: { $notes }

                    Visit this link to confirm the new time:
                    { $confirm_url }

                    Or this link if you want to cancel the booking instead:
                    { $cancel_url }

                    If you don't respond within 24 hours, the booking will return to its original time.

                    {-brand-footer}
# Variables:
# $owner_name (String) - Name of the person who owns the schedule
# $owner_email (String) - Email of the person who owns the schedule
# $schedule_name (String) - The name of the schedule used to book the appointment
modify-mail-html-heading = { $owner_name } ({ $owner_email }) has modified your booking in { $schedule_name }.
modify-mail-html-badge = Modified
modify-mail-html-previous-time = Previous time
modify-mail-html-new-time = New time
modify-mail-html-notes-heading = Reason for the change:
modify-mail-no-reason = No reason given.
modify-mail-html-expiry = If you don't respond within 24 hours, the booking will return to its original time.
modify-mail-html-confirm-action = Confirm new time
modify-mail-html-cancel-action = Cancel booking

## Modified Appointment Decision

# Variables:
# $name (String) - Name of the person who booked the appointment
modify-decision-mail-subject-confirmed = Booking modification confirmed by { $name }
# Variables:
# $name (String) - Name of the person who booked the appointment
modify-decision-mail-subject-cancelled = Booking cancelled by { $name }
# Variables:
# $name (String) - Name of the person who booked the appointment
# $email (String) - Email of the person who booked the appointment
# $date (String) - Date of the new appointment
modify-decision-mail-plain-confirmed = { $name } ({ $email }) has confirmed the new time for their booking: { $date }

                    {-brand-footer}
# Variables:
# $name (String) - Name of the person who booked the appointment
# $email (String) - Email of the person who booked the appointment
# $date (String) - Date of the appointment
modify-decision-mail-plain-cancelled = { $name } ({ $email }) has cancelled their booking: { $date }

                    {-brand-footer}
# Variables:
# $schedule_name (String) - The name of the schedule used to book the appointment
modify-decision-html-heading-text-confirmed = has confirmed the new time in { $schedule_name }:
# Variables:
# $schedule_name (String) - The name of the schedule used to book the appointment
modify-decision-html-heading-text-cancelled = has cancelled the booking in { $schedule_name }:

## Zoom Invite Link Failed

zoom-invite-failed-subject = Zoom Meeting Link Creation Error
# Variables:
# $title - The appointment's title
zoom-invite-failed-html-heading = Unfortunately there was an error creating your Zoom meeting for your upcoming appointment: { $title }.
# Variables:
# $title - The appointment's title
zoom-invite-failed-plain = Unfortunately there was an error creating your Zoom meeting for your upcoming appointment: { $title }.
                           {-brand-footer}

## Support Request

# Variables:
# $topic (String) - Custom subject from the requestee
support-mail-subject = Support request: { $topic }
# Variables:
# $requestee_name (String) - Name of the person who did the request
# $requestee_email (String) - Email address of the person who did the request
support-mail-html-heading = { $requestee_name } ({ $requestee_email }) send the following request via the support form on {-brand-name}.
# Variables:
# $topic (String) - Topic selected by the person who did the request
support-mail-html-topic = { $topic }
# Variables:
# $details (String) - Detailed description given by the person who did the request
support-mail-html-details = { $details }
# Variables:
# $requestee_name (String) - Name of the person who did the request
# $requestee_email (String) - Email address of the person who did the request
# $topic (String) - Topic selected by the person who did the request
# $details (String) - Detailed description given by the person who did the request
support-mail-plain = { $requestee_name } ({ $requestee_email }) sent the following request via the support form on {-brand-name}.
                    Topic: { $topic }
                    Details: { $details }
                    {-brand-footer}
