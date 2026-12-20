"""Technology categories.

JobVision does not classify technologies, so the category is derived from this
explicit, editable map. Names are matched case-insensitively against the
canonical technology names stored in the database. A technology that is not
listed has NO category (``category_key() -> None``); it is reported as
"uncategorized" and never guessed.

To classify more technologies, add their names to the right tuple below.
"""

from __future__ import annotations

UNCATEGORIZED_KEY = "uncategorized"

# key -> (Persian title, names)
CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "language": (
        "زبان برنامه‌نویسی",
        (
            "Python", "JavaScript", "TypeScript", "Java", "C#", "C++", "C", "PHP", "Go", "Golang",
            "Rust", "Kotlin", "Swift", "Dart", "Ruby", "Scala", "R", "MATLAB", "Perl", "Lua",
            "Objective-C", "Bash", "Shell", "PowerShell", "Assembly", "VB.NET", "Delphi",
        ),
    ),
    "framework": (
        "فریم‌ورک و کتابخانه",
        (
            "Django", "Flask", "FastAPI", "Laravel", "Symfony", "CodeIgniter", "Spring", "Spring Boot",
            ".NET", ".NET Core", "ASP.NET", "ASP.NET Core", "Node.js", "Express", "NestJS", "React",
            "React Native", "Next.js", "Nuxt.js", "Vue", "Vue.js", "Angular", "Svelte", "jQuery",
            "Bootstrap", "Tailwind CSS", "Redux", "Flutter", "Qt", "Hibernate", "Entity Framework",
            "Django REST Framework", "Celery", "Android", "iOS",
        ),
    ),
    "database": (
        "پایگاه داده",
        (
            "SQL", "PostgreSQL", "MySQL", "MariaDB", "Microsoft SQL Server", "SQL Server", "Oracle",
            "SQLite", "MongoDB", "Redis", "Elasticsearch", "Cassandra", "Neo4j", "ClickHouse",
            "NoSQL", "PL/SQL", "T-SQL",
        ),
    ),
    "devops": (
        "زیرساخت و DevOps",
        (
            "Docker", "Kubernetes", "Linux", "Ubuntu", "CentOS", "Windows Server", "Ansible", "Terraform",
            "Jenkins", "GitLab CI", "GitHub Actions", "CI/CD", "Nginx", "Apache", "AWS", "Azure", "GCP",
            "Kafka", "RabbitMQ", "Prometheus", "Grafana", "ELK", "Zabbix", "PRTG", "Cacti", "Nagios",
            "VMware", "Proxmox", "OpenStack", "Active Directory", "Helm",
        ),
    ),
    "network": (
        "شبکه و امنیت",
        (
            "Cisco", "CCNA", "CCNP", "MikroTik", "MTCNA", "MTCWE", "TCP/IP", "VPN", "Firewall",
            "Fortinet", "FortiGate", "Juniper", "Palo Alto", "Wireshark", "Network+", "Security+",
            "BGP", "OSPF", "VLAN", "Wi-Fi",
        ),
    ),
    "data-ai": (
        "داده و هوش مصنوعی",
        (
            "Pandas", "NumPy", "TensorFlow", "PyTorch", "Keras", "scikit-learn", "OpenCV", "Power BI",
            "Tableau", "Spark", "Hadoop", "Airflow", "Machine Learning", "Deep Learning", "NLP", "LLM",
            "Jupyter", "Hugging Face",
        ),
    ),
    "design": (
        "طراحی و رابط کاربری",
        (
            "Figma", "Adobe XD", "Sketch", "Photoshop", "Illustrator", "After Effects", "InVision",
            "Zeplin", "HTML", "CSS", "SASS", "SCSS",
        ),
    ),
    "testing": (
        "تست و کیفیت",
        (
            "Selenium", "Postman", "JUnit", "pytest", "Cypress", "Jest", "JMeter", "SoapUI", "Appium",
            "TestNG", "Playwright", "Robot Framework", "Cucumber", "LoadRunner", "SonarQube",
        ),
    ),
    "api": (
        "API و معماری",
        ("REST API", "RESTful", "GraphQL", "gRPC", "SOAP", "WebSocket", "Microservices", "OpenAPI", "Swagger"),
    ),
    "tools": (
        "ابزار و روش‌های کاری",
        (
            "Git", "GitHub", "GitLab", "Bitbucket", "Jira", "Confluence", "Trello", "Excel",
            "Visual Studio", "VS Code", "Agile", "Scrum", "Kanban", "ITIL", "UML", "BPMN",
        ),
    ),
}

UNCATEGORIZED_TITLE = "دسته‌بندی‌نشده"

_BY_NAME: dict[str, str] = {
    name.casefold(): key for key, (_title, names) in CATEGORIES.items() for name in names
}
TITLES: dict[str, str] = {key: title for key, (title, _names) in CATEGORIES.items()}
TITLES[UNCATEGORIZED_KEY] = UNCATEGORIZED_TITLE
CHOICES: list[tuple[str, str]] = list(TITLES.items())


def category_key(name: str) -> str | None:
    """Category key of a technology name, or None when it is not classified."""
    return _BY_NAME.get(" ".join((name or "").split()).casefold())


def category_title(name: str) -> str | None:
    key = category_key(name)
    return TITLES[key] if key else None


def names_in_category(key: str) -> list[str]:
    """Lower-cased names that belong to ``key`` (for database filtering)."""
    return [name for name, value in _BY_NAME.items() if value == key]


def all_classified_names() -> list[str]:
    return list(_BY_NAME)
