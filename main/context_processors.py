from .models import SiteContent


def site(request):
    """Makes the editable wording and contact details available to every page"""
    return {'site': SiteContent.load()}
