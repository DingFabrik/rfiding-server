from rest_framework.pagination import PageNumberPagination


class PageLengthPagination(PageNumberPagination):
    """Mirrors `BaseListView.get_paginate_by`: page size follows the user's preference.

    A `page_size` query parameter overrides it, up to `max_page_size`.
    """

    page_size_query_param = "page_size"
    max_page_size = 300

    def get_page_size(self, request):
        user = request.user
        # The fallback when the request doesn't pass a valid `page_size`.
        self.page_size = user.page_length if user and user.is_authenticated else 50
        return super().get_page_size(request)
