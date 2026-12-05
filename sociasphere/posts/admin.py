from django.contrib import admin

from .models import (
    Comment,
    CommentLike,
    Hashtag,
    Poll,
    PollOption,
    PollVote,
    Post,
    PostEditHistory,
    PostHashtag,
    PostImage,
    PostVideo,
    PostView,
)


class PostImageInline(admin.TabularInline):
    model = PostImage
    extra = 0


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'user', 'state', 'visibility', 'created_at', 'like_count', 'comment_count',
    )
    list_filter = ('state', 'visibility')
    search_fields = ('body', 'user__username')
    inlines = [PostImageInline]


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'post', 'author', 'created_at', 'is_deleted', 'like_count')
    list_filter = ('is_deleted', 'is_pending')
    search_fields = ('body', 'author__username')


admin.site.register(
    [
        Hashtag,
        PostHashtag,
        PostImage,
        PostVideo,
        PostView,
        Poll,
        PollOption,
        PollVote,
        PostEditHistory,
        CommentLike,
    ]
)