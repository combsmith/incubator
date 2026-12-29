# Question for Apple — draft, not sent

Send through App Review contact or Developer Support from the CombSmith developer account.

> We are designing an iPhone mood diary. Entries contain a mood, activities and a note. They are stored only on the
> device. We may also read and write State of Mind entries in HealthKit, with permission.
>
> Guideline 5.1.3(ii) says apps may not store personal health information in iCloud. Please confirm:
>
> 1. Do mood entries typed by the user count as personal health information under this rule?
> 2. May the user save an encrypted backup file through the system file picker, if they choose a folder in iCloud Drive?
> 3. May the app save later backups to that same folder automatically?
> 4. Is the app's data allowed in the normal iCloud device backup, or must we exclude it?
> 5. Do the answers change if the app does not use HealthKit?

| Answer | Effect on the design |
|---|---|
| 2 and 3 allowed | Build automatic backup as planned |
| Only 2 allowed | One-tap backup with a reminder |
| Neither allowed | Backup to the device or a computer only; review whether the idea still holds |
