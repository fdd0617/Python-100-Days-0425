"""Curated, deterministic exercises. Import stays draft; these are explicitly published."""
from django.db import transaction

from .models import Blank, Exercise, Lesson, RuntimeProfile, TestCase
from .services import publish_exercise

# day, title, template, blank definitions (key, kind, hint, answer), stdin/stdout tests
EXAMPLES = [
    (2, '第一次输出', 'print({{message}})', [('message', 'expression', '使用字符串输出：你好，Python！', "'你好，Python！'")], [('', '你好，Python！\n')]),
    (3, '把输入变成数字', "age = {{convert}}(input())\nprint(age + 1)", [('convert', 'identifier', '把输入的字符串转换成整数。', 'int')], [('18\n', '19\n'), ('0\n', '1\n'), ('99\n', '100\n')]),
    (4, '华氏温度转换', "fahrenheit = float(input())\ncelsius = {{formula}}\nprint(f'{celsius:.1f}')", [('formula', 'expression', '摄氏温度 =（华氏温度 - 32）÷ 1.8。', '(fahrenheit - 32) / 1.8')], [('32\n', '0.0\n'), ('212\n', '100.0\n'), ('68\n', '20.0\n')]),
    (4, '取出个位数字', 'number = int(input())\nprint({{last_digit}})', [('last_digit', 'expression', '对 10 取余数可以得到非负整数的个位。', 'number % 10')], [('123\n', '3\n'), ('90\n', '0\n'), ('7\n', '7\n')]),
    (5, '判断及格', "score = int(input())\n{{condition}} score >= 60:\n    print('及格')\nelse:\n    print('继续努力')", [('condition', 'keyword', '用条件分支检查成绩。', 'if')], [('60\n', '及格\n'), ('59\n', '继续努力\n'), ('100\n', '及格\n')]),
    (5, '判断闰年', "year = int(input())\nis_leap = {{condition}}\nprint(is_leap)", [('condition', 'expression', '能被 4 整除且不能被 100 整除，或者能被 400 整除。', '(year % 4 == 0 and year % 100 != 0) or year % 400 == 0')], [('2000\n', 'True\n'), ('1900\n', 'False\n'), ('2024\n', 'True\n'), ('2023\n', 'False\n')]),
    (6, '从 1 累加到 n', 'n = int(input())\ntotal = 0\nfor number in {{numbers}}:\n    total += number\nprint(total)', [('numbers', 'expression', 'range 的右端点不包含在范围内。', 'range(1, n + 1)')], [('1\n', '1\n'), ('10\n', '55\n'), ('100\n', '5050\n')]),
    (6, '累加偶数', 'n = int(input())\ntotal = 0\nnumber = 2\nwhile number <= n:\n    total += number\n    number += {{step}}\nprint(total)', [('step', 'expression', '从一个偶数前进到下一个偶数。', '2')], [('1\n', '0\n'), ('10\n', '30\n'), ('11\n', '30\n')]),
    (7, '斐波那契数列', 'n = int(input())\na, b = 0, 1\nfor _ in range(n):\n    a, b = b, {{next_value}}\nprint(a)', [('next_value', 'expression', '新的下一项是更新前的两项之和。', 'a + b')], [('0\n', '0\n'), ('1\n', '1\n'), ('10\n', '55\n')]),
    (8, '列表索引', "colors = ['红', '绿', '蓝']\nindex = int(input())\nprint({{element}})", [('element', 'expression', '使用方括号和变量 index 访问元素。', 'colors[index]')], [('0\n', '红\n'), ('2\n', '蓝\n'), ('-1\n', '蓝\n')]),
    (9, '列表生成式', 'n = int(input())\nsquares = [{{square}} for number in range(1, n + 1)]\nprint(squares)', [('square', 'expression', '每个元素是 number 的平方。', 'number ** 2')], [('0\n', '[]\n'), ('1\n', '[1]\n'), ('4\n', '[1, 4, 9, 16]\n')]),
    (9, '对列表排序', 'numbers = [int(value) for value in input().split()]\nnumbers.{{method}}()\nprint(numbers)', [('method', 'identifier', '调用列表原地升序排序的方法。', 'sort')], [('3 1 2\n', '[1, 2, 3]\n'), ('2 2 -1\n', '[-1, 2, 2]\n')]),
    (10, '交换两个变量', "a, b = input().split()\na, b = {{values}}\nprint(a, b)", [('values', 'expression', '先打包 b 和 a，再解包到左侧。', 'b, a')], [('hello world\n', 'world hello\n'), ('1 9\n', '9 1\n')]),
    (11, '反转字符串', 'text = input()\nprint({{reversed_text}})', [('reversed_text', 'expression', '字符串切片的步长可以是 -1。', 'text[::-1]')], [('Python\n', 'nohtyP\n'), ('你好\n', '好你\n'), ('\n', '\n')]),
    (11, '清理首尾空白', "text = input()\nprint(text.{{method}}())", [('method', 'identifier', '字符串的方法可以删除首尾空格。', 'strip')], [('  hello  \n', 'hello\n'), (' a b \n', 'a b\n')]),
    (12, '集合去重', 'numbers = [int(value) for value in input().split()]\nunique = {{constructor}}(numbers)\nprint(sorted(unique))', [('constructor', 'identifier', '用集合类型自动去除重复元素。', 'set')], [('3 1 3 2\n', '[1, 2, 3]\n'), ('9 9 9\n', '[9]\n')]),
    (13, '安全读取字典', "scores = {'小明': 90, '小红': 95}\nname = input()\nprint(scores.{{method}}(name, 0))", [('method', 'identifier', '这个方法可以为不存在的键指定默认值。', 'get')], [('小明\n', '90\n'), ('小红\n', '95\n'), ('小李\n', '0\n')]),
    (14, '函数返回值', 'def add(a, b):\n    {{action}} a + b\n\na, b = map(int, input().split())\nprint(add(a, b))', [('action', 'keyword', '将计算结果返回给调用者。', 'return')], [('2 3\n', '5\n'), ('-5 2\n', '-3\n'), ('0 0\n', '0\n')]),
    (15, '最大公约数', 'def gcd(a, b):\n    while b:\n        a, b = b, {{remainder}}\n    return a\n\na, b = map(int, input().split())\nprint(gcd(a, b))', [('remainder', 'expression', '辗转相除法：新的 b 是 a 除以 b 的余数。', 'a % b')], [('48 18\n', '6\n'), ('7 3\n', '1\n'), ('10 0\n', '10\n')]),
    (16, '用 lambda 指定排序规则', "words = input().split()\nprint(sorted(words, key={{key_function}}))", [('key_function', 'expression', '构造一个返回字符串长度的 lambda 函数。', 'lambda word: len(word)')], [('aaaa b ccc\n', "['b', 'ccc', 'aaaa']\n"), ('xx z yyy\n', "['z', 'xx', 'yyy']\n")]),
    (17, '递归阶乘', 'def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial({{next_n}})\n\nprint(factorial(int(input())))', [('next_n', 'expression', '每次递归让参数向终止条件靠近 1。', 'n - 1')], [('0\n', '1\n'), ('1\n', '1\n'), ('5\n', '120\n')]),
    (18, '初始化对象属性', 'class Student:\n    def __init__(self, name):\n        self.{{attribute}} = name\n\nstudent = Student(input())\nprint(student.name)', [('attribute', 'identifier', '属性名要与读取时的 student.name 一致。', 'name')], [('小明\n', '小明\n'), ('Ada\n', 'Ada\n')]),
    (19, '调用父类初始化方法', 'class Person:\n    def __init__(self, name):\n        self.name = name\n\nclass Student(Person):\n    def __init__(self, name):\n        {{parent}}.__init__(name)\n\nprint(Student(input()).name)', [('parent', 'expression', '使用 super() 访问父类方法。', 'super()')], [('Ada\n', 'Ada\n'), ('小红\n', '小红\n')]),
    (20, '程序员工资结算', "class Programmer:\n    def __init__(self, working_hours):\n        self.working_hours = working_hours\n\n    def get_salary(self):\n        return {{salary}}\n\nhours = int(input())\nprint(f'{Programmer(hours).get_salary():.2f}')", [('salary', 'expression', '每个工时支付 200 元。', '200 * self.working_hours')], [('0\n', '0.00\n'), ('160\n', '32000.00\n'), ('1\n', '200.00\n')]),
]


@transaction.atomic
def seed_examples():
    runtime, _ = RuntimeProfile.objects.get_or_create(name='Python 标准库')
    count = 0
    for index, (day, title, code, blanks, cases) in enumerate(EXAMPLES, 1):
        lesson = Lesson.objects.filter(day_number=day, group='Day01-20').order_by('source_path').first()
        if not lesson:
            continue
        exercise, created = Exercise.objects.get_or_create(source_reference=f'curated:basic-{index:02d}', defaults={
            'lesson': lesson, 'title': title, 'starter_code': code, 'runtime_profile': runtime,
            'sort_order': 1000 + index, 'anchor_index': 0,
            'prompt': '补齐高亮空位。程序将使用多组输入检查结果，注意边界情况。',
            'solution_answers': {key: answer for key, _, _, answer in blanks},
        })
        if not created:
            changed = []
            if not exercise.input_description:
                exercise.input_description = '程序从标准输入读取数据；请按示例中的格式提供输入。'
                changed.append('input_description')
            if not exercise.output_description:
                exercise.output_description = '每组测试都要求输出与示例完全一致，包括内容、顺序、空格和换行。不要输出额外说明。'
                changed.append('output_description')
            if not exercise.examples:
                exercise.examples = [{'input': stdin, 'output': stdout} for stdin, stdout in cases[:1]]
                changed.append('examples')
            if changed:
                exercise.save(update_fields=changed + ['updated_at'])
                if exercise.current_version_id:
                    publish_exercise(exercise)
            continue
        exercise.input_description = '程序从标准输入读取数据；请按示例中的格式提供输入。'
        exercise.output_description = '每组测试都要求输出与示例完全一致，包括内容、顺序、空格和换行。不要输出额外说明。'
        exercise.examples = [{'input': stdin, 'output': stdout} for stdin, stdout in cases[:1]]
        exercise.save(update_fields=['input_description', 'output_description', 'examples', 'updated_at'])
        for order, (key, kind, hint, answer) in enumerate(blanks):
            Blank.objects.create(exercise=exercise, key=key, kind=kind, hint=hint, sort_order=order)
        for order, (stdin, stdout) in enumerate(cases):
            TestCase.objects.create(exercise=exercise, stdin=stdin, expected_stdout=stdout, sort_order=order)
        publish_exercise(exercise)
        count += 1
    return count


@transaction.atomic
def seed_extended_exercises():
    """Publish one safe, full-code syntax exercise for later Python examples.

    Imported examples that need databases, network access, browser automation or
    third-party packages remain drafts for manual runtime/test configuration.
    """
    runtime, _ = RuntimeProfile.objects.get_or_create(name='Python 标准库')
    count = 0
    candidates = Exercise.objects.filter(
        lesson__day_number__gt=20,
        lesson__group__startswith='Day',
        status='draft',
        current_version__isnull=True,
    ).select_related('lesson').prefetch_related('blanks', 'test_cases').order_by('lesson__sort_order', 'sort_order', 'id')
    selected_lessons = set(Exercise.objects.filter(
        lesson__day_number__gt=20,
        lesson__group__startswith='Day',
        status='published',
        current_version__isnull=False,
    ).values_list('lesson_id', flat=True))
    for exercise in candidates:
        if exercise.lesson_id in selected_lessons or exercise.blanks.exists() or exercise.test_cases.exists():
            continue
        code = exercise.starter_code or ''
        if not code.strip() or len(code.encode('utf-8')) > 65536 or '{{' in code or '}}' in code:
            continue
        selected_lessons.add(exercise.lesson_id)
        exercise.title = f'{exercise.lesson.title} · 代码练习'[:200]
        exercise.prompt = (
            f'请根据“{exercise.lesson.title}”的知识点编辑下面的完整 Python 程序。'
            '本练习先检查代码语法；涉及数据库、网络或第三方库的示例，请在对应课程环境中继续实践。'
        )
        exercise.runtime_profile = runtime
        exercise.solution_answers = {}
        exercise.save(update_fields=['title', 'prompt', 'runtime_profile', 'solution_answers', 'updated_at'])
        TestCase.objects.create(exercise=exercise, mode='syntax', sort_order=0)
        publish_exercise(exercise)
        count += 1
    return count
