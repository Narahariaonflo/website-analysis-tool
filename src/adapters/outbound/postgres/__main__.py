"""Apply pending PostgreSQL migrations. Not used at application startup."""

from adapters.outbound.postgres.migrate import main


if __name__ == "__main__":
    main()
