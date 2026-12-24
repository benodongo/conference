from django.core.management.base import BaseCommand

from events.guest import sweep


class Command(BaseCommand):
    help = "Remove expired guest databases and their private uploads."

    def handle(self, *args, **options):
        sweep()
