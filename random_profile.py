"""
Рандомизация профиля при регистрации: сербские имена, фамилии, должности, компании.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any


# --- Имена (латиница, как в паспорте / на community.arc.io) ---
MALE_FIRST_NAMES = (
    "Nikola",
    "Marko",
    "Stefan",
    "Luka",
    "Nemanja",
    "Milan",
    "Petar",
    "Aleksandar",
    "Dusan",
    "Ivan",
    "Filip",
    "Vuk",
    "Mihajlo",
    "Andrija",
    "Uros",
    "Strahinja",
    "Bogdan",
    "Vladimir",
    "Dejan",
    "Zoran",
)

FEMALE_FIRST_NAMES = (
    "Ana",
    "Marija",
    "Jelena",
    "Milica",
    "Teodora",
    "Sara",
    "Nina",
    "Katarina",
    "Jovana",
    "Tamara",
    "Ivana",
    "Mina",
    "Helena",
    "Sofija",
    "Andjela",
    "Tijana",
    "Aleksandra",
    "Danica",
    "Maja",
    "Una",
)

SURNAMES = (
    "Jovic",
    "Petrovic",
    "Nikolic",
    "Markovic",
    "Djordjevic",
    "Stojanovic",
    "Ilic",
    "Pavlovic",
    "Milosevic",
    "Popovic",
    "Stankovic",
    "Lazic",
    "Kostic",
    "Savic",
    "Todorovic",
    "Radovic",
    "Vukovic",
    "Mitic",
    "Ristic",
    "Antic",
    "Cvetkovic",
    "Filipovic",
    "Jankovic",
    "Simic",
    "Duric",
    "Gajic",
    "Vasic",
    "Babic",
    "Tomic",
    "Zivkovic",
)

# Должности (EN — как в HAR регистрации; понятны международной аудитории Arc)
POSITIONS = (
    "Software Engineer",
    "Senior Software Developer",
    "Python Developer",
    "Backend Developer",
    "Full Stack Developer",
    "DevOps Engineer",
    "Cloud Engineer",
    "Data Engineer",
    "Machine Learning Engineer",
    "Blockchain Developer",
    "Smart Contract Developer",
    "Product Manager",
    "Technical Product Manager",
    "Project Manager",
    "QA Engineer",
    "Security Engineer",
    "Solutions Architect",
    "Business Analyst",
    "Growth Manager",
    "Community Manager",
    "UX Designer",
    "UI/UX Designer",
    "Marketing Manager",
    "Finance Analyst",
    "Legal Counsel",
    "Operations Manager",
    "Customer Success Manager",
    "IT Consultant",
    "Systems Administrator",
    "Mobile Developer",
)

# Компании (Сербия + региональный IT)
COMPANIES = (
    "Nordeus",
    "Levi9",
    "Seven Bridges",
    "Quantox Technology",
    "Holycode",
    "Vastix",
    "Symphony",
    "Comtrade Digital Services",
    "Zühlke",
    "Hooloovoo",
    "Badin Soft",
    "Gauss Box",
    "ExeNet",
    "Cetrea",
    "Cubes",
    "Devana",
    "InterVenture",
    "MDS Laboratorija",
    "Vip mobile",
    "Telekom Srbija",
    "NCR Voyix",
    "Schneider Electric DMS",
    "RT-RK",
    "Hemisfera",
    "Itekako",
    "Braintribe",
    "Carnetsoft",
    "Belit",
    "Engineering Hub",
    "Digital Serbia",
    "Startit Centar",
    "ICT Hub",
    "Science Technology Park Belgrade",
    "Hartmann CODE",
    "Vivify Ideas",
    "LotusFlare",
    "Cognyte",
    "Infostud",
    "Mainstream",
    "Telenor",
    "Endava",
    "Accenture",
    "Deloitte",
    "PwC",
    "EY",
    "KPMG",
    "Raiffeisen banka",
    "NLB Komercijalna banka",
    "Erste Bank",
    "NIS",
    "Hemofarm",
    "Fiat Chrysler Automobiles Serbia",
    "Gomex",
    "Impuls",
    "PanonIT",
    "Voxent",
    "Zenitech",
)


@dataclass
class RandomSignupProfile:
    first_name: str
    last_name: str
    position: str
    company: str
    gender: str = "m"

    def to_signup_info(self, email: str, linkedin_url: str = "") -> dict[str, Any]:
        return {
            "firstName": self.first_name,
            "lastName": self.last_name,
            "position": self.position,
            "company": self.company,
            "linkedInUrl": linkedin_url,
            "email": email,
        }


def generate_serbian_signup_profile(
    *,
    female_chance: float = 0.45,
) -> RandomSignupProfile:
    """Случайный набор: имя + фамилия + должность + компания."""
    is_female = random.random() < female_chance
    first = random.choice(FEMALE_FIRST_NAMES if is_female else MALE_FIRST_NAMES)
    last = random.choice(SURNAMES)
    position = random.choice(POSITIONS)
    company = random.choice(COMPANIES)

    return RandomSignupProfile(
        first_name=first,
        last_name=last,
        position=position,
        company=company,
        gender="f" if is_female else "m",
    )


def apply_random_profile_to_account_fields(profile: RandomSignupProfile) -> dict[str, str]:
    """Поля для сохранения в БД profiles."""
    return {
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "position": profile.position,
        "company": profile.company,
    }
