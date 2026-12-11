from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html

from .models import Blank, Exercise, ExerciseVersion, Lesson, Progress, RuntimeProfile, Submission, TestCase
from .services import publish_exercise


class BlankInline(admin.TabularInline):
    model = Blank
    extra = 0


class TestInline(admin.StackedInline):
    model = TestCase
    extra = 0


@admin.register(Exercise)
class ExerciseAdmin(admin.ModelAdmin):
    list_display = ('title', 'lesson', 'status', 'review_needed', 'preview_link')
    list_filter = ('status', 'review_needed', 'lesson__group')
    search_fields = ('title', 'source_reference')
    autocomplete_fields = ['lesson']
    inlines = [BlankInline, TestInline]
    readonly_fields = ['status', 'current_version', 'source_reference', 'source_code', 'source_hash', 'preview_link']
    exclude = ['slug']
    actions = ['publish', 'archive']

    @admin.display(description='预览 / 试运行')
    def preview_link(self, obj):
        return format_html('<a href="{}">预览与运行草稿</a>', reverse('preview-exercise', args=[obj.pk])) if obj.pk else '请先保存题目'

    @admin.action(description='验证配置并发布新版本')
    def publish(self, request, queryset):
        for exercise in queryset:
            try:
                publish_exercise(exercise)
                self.message_user(request, f'已发布：{exercise.title}')
            except ValidationError as exc:
                self.message_user(request, f'{exercise.title}：{exc}', messages.ERROR)

    @admin.action(description='下线所选题目')
    def archive(self, request, queryset):
        queryset.update(status='archived')


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ('title', 'day_number', 'group', 'is_published')
    list_filter = ('group', 'is_published')
    search_fields = ('title', 'source_path')
    readonly_fields = ('source_hash', 'body_html')
    exclude = ['slug']

    def save_model(self, request, obj, form, change):
        if not obj.slug:
            from .models import stable_slug
            obj.slug = stable_slug(obj.source_path, obj.title)
        super().save_model(request, obj, form, change)


@admin.register(RuntimeProfile)
class RuntimeProfileAdmin(admin.ModelAdmin):
    list_display = ('name', 'docker_image', 'enabled', 'timeout_seconds', 'memory_limit')


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.method in {'GET', 'HEAD', 'OPTIONS'}

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ExerciseVersion)
class VersionAdmin(ReadOnlyAdmin):
    list_display = ('exercise', 'version', 'created_at')


@admin.register(Submission)
class SubmissionAdmin(ReadOnlyAdmin):
    list_display = ('id', 'user', 'exercise', 'status', 'is_preview', 'created_at')
    list_filter = ('status', 'is_preview')


@admin.register(Progress)
class ProgressAdmin(ReadOnlyAdmin):
    list_display = ('user', 'exercise', 'completed', 'updated_at')
