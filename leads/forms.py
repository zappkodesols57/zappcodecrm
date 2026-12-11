import re
from datetime import datetime, date
from django.utils import timezone
from django import forms
from django.db import models
from django.db.models import Q
from accounts.models import User, Hospital
from .models import Lead, SourceCategory, LeadSource, Campaign, Course, Trainer, Batch, LeadStage, Tag, HospitalBranch, HospitalDepartment, HospitalDoctor, HospitalDisease, LeadCustomField


class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = [
            "name", "mobile", "alternate_mobile", "email", "city", "state", "location",
            "education", "qualification", "graduation_year",
            "course", "lead_type", "temperature", "intent_level", "stage", "deal_status", "deal_status", "inquiry_date",
            "source_category", "lead_source", "campaign", "ad_platform", "campaign_id_text",
            "referral_type", "referral_person", "referral_contact", "referral_notes", "landing_page",
            "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
            "assigned_to", "assigned_manager",
            "notes", "tags",
        ]
        widgets = {
            "inquiry_date": forms.DateInput(attrs={"type": "date"}),
            "mobile": forms.TextInput(attrs={
                "class": "form-control",
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit mobile number",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            }),
            "alternate_mobile": forms.TextInput(attrs={
                "class": "form-control",
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit alternate mobile",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            }),
            "email": forms.EmailInput(attrs={
                "class": "form-control",
                "placeholder": "name@example.com",
                "pattern": r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
                "title": "Please enter a valid email address containing '@' (e.g. name@example.com)",
            }),
            "graduation_year": forms.TextInput(attrs={
                "class": "form-control",
                "maxlength": "4",
                "minlength": "4",
                "pattern": r"^(19|20)\d{2}$",
                "inputmode": "numeric",
                "placeholder": "YYYY (e.g. 2024)",
                "title": "Please enter a valid 4-digit year (e.g. 2024)",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,4)",
            }),
            "notes": forms.Textarea(attrs={"rows": 3}),
            "referral_notes": forms.Textarea(attrs={"rows": 2}),
            "tags": forms.SelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        self.current_user = user
        super().__init__(*args, **kwargs)
        if "intent_level" in self.fields:
            self.fields["intent_level"].widget.attrs.update({"class": "form-select no-tom-select"})
            self.fields["intent_level"].label = "Lead Intent Level"
        
        if user and user.role == User.Role.LEAD_ATTENDENT:
            if "assigned_to" in self.fields:
                self.fields["assigned_to"].queryset = User.objects.filter(pk=user.pk)
                self.fields["assigned_to"].empty_label = None
                self.fields["assigned_to"].initial = user
            if "assigned_manager" in self.fields:
                self.fields.pop("assigned_manager")
        elif user and not user.can_assign_leads:
            if "assigned_to" in self.fields:
                self.fields.pop("assigned_to")
            if "assigned_manager" in self.fields:
                self.fields.pop("assigned_manager")
        else:
            # Filter assigned_to and assigned_manager by business / entity
            user_biz = getattr(user, "business", None)
            if "assigned_to" in self.fields:
                if user and user_biz:
                    # For business, only Lead Attendants, Counsellors, and HR should be eligible assignees
                    self.fields["assigned_to"].queryset = User.objects.filter(
                        is_active=True,
                        is_approved=True,
                        hospital=user_biz,
                        role__in=[User.Role.LEAD_ATTENDENT, User.Role.COUNSELLOR]
                    ).order_by("first_name", "username")
                else:
                    # Global Super Admin: assign to Counsellor, HR, Lead Attendant
                    self.fields["assigned_to"].queryset = User.objects.filter(
                        is_active=True,
                        is_approved=True,
                        role__in=[User.Role.COUNSELLOR, User.Role.LEAD_ATTENDENT]
                    ).order_by("first_name", "username")
            if "assigned_manager" in self.fields:
                if user and user_biz:
                    self.fields["assigned_manager"].queryset = User.objects.filter(is_active=True, is_approved=True, hospital=user_biz, role__in=[User.Role.SUPER_ADMIN, User.Role.ADMIN, User.Role.MANAGER])
                else:
                    self.fields["assigned_manager"].queryset = User.objects.filter(is_active=True, is_approved=True, role__in=[User.Role.SUPER_ADMIN, User.Role.ADMIN, User.Role.MANAGER])

        # Determine tenant and business type
        user_business = getattr(user, "business", None) or getattr(user, "hospital", None)
        inst_business = getattr(self.instance, "business", None) or getattr(self.instance, "hospital", None) if (self.instance and self.instance.pk) else None
        target_business = inst_business or user_business
        
        # Explicit Industry Tenant Detection - strictly based on business.industry / user.industry
        biz_industry = getattr(target_business, "industry", None) or getattr(user, "industry", None)
        is_hospital_tenant = (biz_industry == "HOSPITAL")
        is_academy_tenant = (biz_industry == "ACADEMY")

        # Filter master choice fields to active options from Master Data
        if "course" in self.fields:
            if target_business:
                qs = Course.objects.filter(is_active=True, hospital=target_business)
            else:
                qs = Course.objects.filter(is_active=True)
            if self.instance and self.instance.pk and self.instance.course:
                qs = qs | Course.objects.filter(pk=self.instance.course.pk)
            self.fields["course"].queryset = qs.distinct().order_by("name")

        if "source_category" in self.fields:
            qs = SourceCategory.objects.filter(is_active=True)
            if self.instance and self.instance.pk and self.instance.source_category:
                qs = qs | SourceCategory.objects.filter(pk=self.instance.source_category.pk)
            self.fields["source_category"].queryset = qs.distinct().order_by("order", "name")

        if "lead_source" in self.fields:
            qs = LeadSource.objects.filter(is_active=True)
            if target_business:
                # 1. Exclude sources that are exclusively used by other businesses
                my_used_source_ids = set(
                    Lead.objects.filter(hospital=target_business, lead_source__isnull=False)
                    .values_list("lead_source_id", flat=True)
                    .distinct()
                )
                other_used_source_ids = set(
                    Lead.objects.exclude(hospital=target_business)
                    .filter(lead_source__isnull=False)
                    .values_list("lead_source_id", flat=True)
                    .distinct()
                )
                other_exclusive_source_ids = other_used_source_ids - my_used_source_ids
                if other_exclusive_source_ids:
                    qs = qs.exclude(id__in=other_exclusive_source_ids)

                # 2. For Academy businesses, explicitly exclude healthcare/hospital-exclusive source names
                if is_academy_tenant:
                    hospital_exclusive_names = [
                        "CBSH", "LUXE", "PRACTO", "Practo", "JUST DIAL", "Just Dial",
                        "ORGANIC LEAD", "GOOGLE", "nan"
                    ]
                    qs = qs.exclude(name__in=hospital_exclusive_names)
            if self.instance and self.instance.pk and self.instance.lead_source:
                qs = qs | LeadSource.objects.filter(pk=self.instance.lead_source.pk)
            self.fields["lead_source"].queryset = qs.distinct().order_by("order", "name")

        if "campaign" in self.fields:
            if target_business:
                qs = Campaign.objects.filter(is_active=True, hospital=target_business)
            else:
                # Global Super Admin: show all active campaigns
                qs = Campaign.objects.filter(is_active=True)
            if self.instance and self.instance.pk and self.instance.campaign:
                qs = qs | Campaign.objects.filter(pk=self.instance.campaign.pk)
            self.fields["campaign"].queryset = qs.distinct().order_by("-id")

        if "stage" in self.fields:
            if is_academy_tenant:
                # Explicit Academy Tenant: show all active academy stages
                if target_business:
                    qs = LeadStage.objects.filter(is_active=True).filter(
                        Q(hospital=target_business) | (Q(business_type=LeadStage.BusinessType.ACADEMY) & Q(hospital__isnull=True))
                    )
                else:
                    qs = LeadStage.objects.filter(is_active=True, business_type__in=[LeadStage.BusinessType.ACADEMY, LeadStage.BusinessType.ALL])
            elif is_hospital_tenant:
                # Explicit Hospital Tenant
                if target_business:
                    qs = LeadStage.objects.filter(is_active=True).filter(
                        Q(hospital=target_business) | (Q(business_type=LeadStage.BusinessType.HOSPITAL) & Q(hospital__isnull=True))
                    )
                else:
                    qs = LeadStage.objects.filter(is_active=True, business_type__in=[LeadStage.BusinessType.HOSPITAL, LeadStage.BusinessType.ALL])
            else:
                # Generic fallback for any future industry
                if target_business:
                    qs = LeadStage.objects.filter(is_active=True, hospital=target_business)
                else:
                    qs = LeadStage.objects.filter(is_active=True)
            if self.instance and self.instance.pk and self.instance.stage:
                qs = qs | LeadStage.objects.filter(pk=self.instance.stage.pk)
            else:
                # New lead created via Add Lead form is already assigned to a user: hide Fresh/New and default to Assigned
                qs = qs.exclude(name__iexact="Fresh").exclude(name__iexact="New")
                assigned_stage = qs.filter(name__iexact="Assigned").first()
                if assigned_stage:
                    self.fields["stage"].initial = assigned_stage.pk
            self.fields["stage"].queryset = qs.distinct().order_by("order", "name")

        for name, field in self.fields.items():
            css = "form-select no-tom-select" if isinstance(field.widget, forms.Select) else ("form-select" if isinstance(field.widget, forms.SelectMultiple) else "form-control")
            field.widget.attrs.setdefault("class", css)
            field.widget.attrs.update({
                "id": f"id_{name}",
                "name": name,
            })
        
        # Define clean, concise, user-friendly placeholders
        short_placeholders = {
            "name": "Full name",
            "mobile": "10-digit mobile number",
            "alternate_mobile": "10-digit alternate mobile",
            "email": "name@example.com",
            "city": "City name",
            "state": "State",
            "location": "Area / Locality / Address",
            "education": "Degree / Field (e.g. B.Tech, BCA)",
            "qualification": "Qualification (e.g. Graduate, 12th)",
            "graduation_year": "e.g. 2024",
            "lead_type": "e.g. Inbound, Walk-in, Referral",
            "ad_platform": "e.g. Meta, Google, LinkedIn",
            "campaign_id_text": "Ad ID or tracking code",
            "referral_person": "Referred by person name",
            "referral_contact": "Referrer phone / contact",
            "referral_notes": "Referral details or context...",
            "landing_page": "Landing page URL / path",
            "utm_source": "utm_source",
            "utm_medium": "utm_medium",
            "utm_campaign": "utm_campaign",
            "utm_term": "utm_term",
            "utm_content": "utm_content",
            "notes": "Add lead notes, conversation summary, or remarks...",
        }

        for field_name, ph in short_placeholders.items():
            if field_name in self.fields:
                self.fields[field_name].widget.attrs["placeholder"] = ph

        # Set clean empty labels for Select dropdown fields
        select_empty_labels = {
            "course": "Select Course",
            "temperature": "Select Temperature",
            "stage": "Select Stage",
            "deal_status": "Select Deal Status",
            "deal_status": "Select Admission Status",
            "source_category": "Select Source Category",
            "lead_source": "Select Lead Source",
            "campaign": "Select Campaign",
            "referral_type": "Select Referral Type",
            "assigned_to": "Select Team Member",
            "assigned_manager": "Select Reporting Manager",
        }

        for field_name, label in select_empty_labels.items():
            if field_name in self.fields:
                if hasattr(self.fields[field_name], "empty_label"):
                    self.fields[field_name].empty_label = label
                self.fields[field_name].widget.attrs.setdefault("data-placeholder", label)

        if "tags" in self.fields:
            self.fields["tags"].widget.attrs.update({
                "class": "form-select tags-input",
                "placeholder": "Type or select tags...",
            })
        if is_academy_tenant:
            # Academy Lead Form: Name, Contact Number (mobile), and Course Interested are strictly required
            required = {"name", "mobile", "course"}
            for name in required:
                if name in self.fields:
                    self.fields[name].required = True
            # Optional in Academy
            for optional_field in ["stage", "inquiry_date", "education", "qualification", "state", "city", "lead_source", "campaign"]:
                if optional_field in self.fields:
                    self.fields[optional_field].required = False
        else:
            required = {"name", "mobile", "stage", "inquiry_date"}
            for name in required:
                if name in self.fields:
                    self.fields[name].required = True

        if "mobile" in self.fields:
            self.fields["mobile"].widget.attrs.update({
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit mobile number",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            })
        if "alternate_mobile" in self.fields:
            self.fields["alternate_mobile"].widget.attrs.update({
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit alternate mobile",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            })
        if "email" in self.fields:
            self.fields["email"].widget.attrs.update({
                "placeholder": "name@example.com",
                "pattern": r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
                "title": "Please enter a valid email address containing '@' (e.g. name@example.com)",
            })

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        if email:
            if "@" not in email or not re.match(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$", email):
                raise forms.ValidationError("Please enter a valid email address with '@' (e.g. name@example.com).")
        return email

    def clean_mobile(self):
        mobile = self.cleaned_data.get("mobile", "")
        if mobile:
            digits = re.sub(r"\D", "", str(mobile))
            if len(digits) == 12 and digits.startswith("91"):
                digits = digits[2:]
            elif len(digits) == 11 and digits.startswith("0"):
                digits = digits[1:]
            if len(digits) != 10:
                raise forms.ValidationError("Mobile number must be exactly 10 digits.")
            return digits
        return mobile

    def clean_alternate_mobile(self):
        alt = self.cleaned_data.get("alternate_mobile", "")
        if alt:
            digits = re.sub(r"\D", "", str(alt))
            if len(digits) == 12 and digits.startswith("91"):
                digits = digits[2:]
            elif len(digits) == 11 and digits.startswith("0"):
                digits = digits[1:]
            if len(digits) != 10:
                raise forms.ValidationError("Alternate mobile number must be exactly 10 digits.")
            return digits
        return alt

    def clean_graduation_year(self):
        year_val = self.cleaned_data.get("graduation_year")
        if year_val is not None and str(year_val).strip() != "":
            raw_str = str(year_val).strip()
            digits = re.sub(r"\D", "", raw_str)
            if not digits:
                return None
            if len(digits) != 4:
                raise forms.ValidationError("Passing year must be a valid 4-digit year (e.g. 2024).")
            year_int = int(digits)
            current_year = timezone.now().year
            # Reasonable range: 1980 to next 10 years
            if year_int < 1980 or year_int > current_year + 10:
                raise forms.ValidationError(f"Please enter a valid passing year between 1980 and {current_year + 10}.")
            return year_int
        return year_val

    def clean_next_followup_date(self):
        fup_date = self.cleaned_data.get("next_followup_date")
        if fup_date:
            today = timezone.localdate()
            if fup_date < today:
                raise forms.ValidationError("Follow-up date cannot be in the past. Please select today or a future date.")
            if fup_date.year > today.year + 2:
                raise forms.ValidationError(f"Invalid follow-up year ({fup_date.year}). Please select a realistic upcoming date.")
        return fup_date

    def clean(self):
        cleaned_data = super().clean()
        stg = cleaned_data.get("stage")
        stg_name = (stg.name if stg else "").strip().lower()
        if "cancel" in stg_name or "lost" in stg_name:
            if "course" in self._errors:
                del self._errors["course"]
            reason = (self.data.get("custom_cancellation_reason") or "").strip()
            if not reason:
                self.add_error(None, "Please provide a Cancellation Reason.")
        today = timezone.localdate()
        max_year = today.year + 2

        # Validate custom_followup_date from form POST (only when stage is an active Follow-up stage)
        custom_fup = self.data.get("custom_followup_date")
        if custom_fup and str(custom_fup).strip() and ("follow" in stg_name and "done" not in stg_name):
            try:
                fup_d = datetime.strptime(str(custom_fup).strip(), "%Y-%m-%d").date()
                if fup_d < today:
                    self.add_error(None, "Follow-up date cannot be in the past. Please select today or a future date.")
                elif fup_d.year > max_year:
                    self.add_error(None, f"Invalid follow-up year ({fup_d.year}). Follow-up date must be within 2 years (up to {max_year}).")
            except ValueError:
                self.add_error(None, "Invalid follow-up date format.")

        # Validate custom_visit_date (only when stage is Visit Planned)
        custom_visit = self.data.get("custom_visit_date")
        if custom_visit and str(custom_visit).strip() and "visit planned" in stg_name:
            try:
                visit_d = datetime.strptime(str(custom_visit).strip(), "%Y-%m-%d").date()
                if visit_d < today:
                    self.add_error(None, "Visit date cannot be in the past. Please select today or a future date.")
                elif visit_d.year > max_year:
                    self.add_error(None, f"Invalid visit year ({visit_d.year}). Visit date must be within 2 years (up to {max_year}).")
            except ValueError:
                self.add_error(None, "Invalid visit date format.")

        # Validate custom_admission_date (only when stage is Admission Planned/Pending)
        custom_adm = self.data.get("custom_admission_date")
        if custom_adm and str(custom_adm).strip() and ("admission planned" in stg_name or "admission pending" in stg_name):
            try:
                adm_d = datetime.strptime(str(custom_adm).strip(), "%Y-%m-%d").date()
                if adm_d < today:
                    self.add_error(None, "Admission expected date cannot be in the past. Please select today or a future date.")
                elif adm_d.year > max_year:
                    self.add_error(None, f"Invalid admission year ({adm_d.year}). Date must be within 2 years (up to {max_year}).")
            except ValueError:
                self.add_error(None, "Invalid admission date format.")

        return cleaned_data

    def clean_tags(self):
        """Allows users to enter new tag strings directly and automatically creates Tag instances."""
        if hasattr(self.data, "getlist"):
            raw_tags = self.data.getlist("tags")
        else:
            tags_val = self.data.get("tags")
            raw_tags = tags_val if isinstance(tags_val, list) else ([tags_val] if tags_val else [])
        if not raw_tags and self.data.get("tags"):
            raw_tags = [self.data.get("tags")]
        
        tag_objects = []
        for item in raw_tags:
            item_str = str(item).strip()
            if not item_str:
                continue
            if item_str.isdigit():
                tag = Tag.objects.filter(pk=int(item_str)).first()
                if tag:
                    tag_objects.append(tag)
                    continue
            # If string tag name, get_or_create
            tag, _ = Tag.objects.get_or_create(name=item_str)
            tag_objects.append(tag)
        return tag_objects


class QuickImportRow:
    """Not a Django form — just a typed container used by the import pipeline."""
    pass


class SourceCategoryForm(forms.ModelForm):
    class Meta:
        model = SourceCategory
        fields = ["name", "order", "is_active"]


class LeadSourceForm(forms.ModelForm):
    class Meta:
        model = LeadSource
        fields = ["name", "category", "order", "is_active"]


class CampaignForm(forms.ModelForm):
    PLATFORM_CHOICES = [
        ("", "--- Select Platform ---"),
        ("Meta", "Meta (Facebook / Instagram)"),
        ("Google Ads", "Google Ads"),
        ("Newspaper", "Newspaper"),
        ("Walk-in", "Walk-in"),
        ("Offline", "Offline / Camp"),
        ("JustDial", "JustDial"),
        ("Practo", "Practo"),
        ("Organic", "Organic / SEO"),
        ("Referral", "Referral"),
        ("Other", "Other"),
    ]
    
    platform = forms.ChoiceField(
        choices=PLATFORM_CHOICES,
        required=False,
        widget=forms.Select(attrs={"class": "form-select"})
    )

    class Meta:
        model = Campaign
        fields = ["name", "platform", "campaign_id", "landing_page", "cost", "start_date", "end_date", "is_active"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"})}


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["name", "base_price", "max_discount", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Full Stack Python", "class": "form-control"}),
            "base_price": forms.NumberInput(attrs={"placeholder": "0", "class": "form-control"}),
            "max_discount": forms.NumberInput(attrs={"placeholder": "0", "class": "form-control"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Brief course overview / syllabus outline...", "class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == "is_active":
                field.widget.attrs["class"] = "form-check-input"
            elif not isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
                field.widget.attrs.setdefault("class", "form-control")


class TrainerForm(forms.ModelForm):
    class Meta:
        model = Trainer
        fields = ["name", "phone", "email", "specialization", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Full Name"}),
            "phone": forms.TextInput(attrs={"placeholder": "Phone number"}),
            "email": forms.EmailInput(attrs={"placeholder": "Email address"}),
            "specialization": forms.TextInput(attrs={"placeholder": "e.g. Python, Data Analytics"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == "is_active":
                field.widget.attrs["class"] = "form-check-input"
            else:
                css = "form-select" if isinstance(field.widget, (forms.Select, forms.SelectMultiple)) else "form-control"
                field.widget.attrs.setdefault("class", css)


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["name", "course", "trainer", "start_time", "end_time", "start_date", "max_strength", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Batch A"}),
            "course": forms.Select(attrs={"class": "form-select"}),
            "trainer": forms.Select(attrs={"class": "form-select"}),
            "start_time": forms.TimeInput(attrs={"type": "time", "class": "form-control"}),
            "end_time": forms.TimeInput(attrs={"type": "time", "class": "form-control"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "max_strength": forms.NumberInput(attrs={"placeholder": "30", "class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "course" in self.fields:
            self.fields["course"].queryset = Course.objects.filter(is_active=True, is_archived=False).order_by("name")
            self.fields["course"].empty_label = "Select Course"
        if "trainer" in self.fields:
            self.fields["trainer"].queryset = Trainer.objects.filter(is_active=True).order_by("name")
            self.fields["trainer"].required = False
            self.fields["trainer"].empty_label = "Select Trainer"
        for name, field in self.fields.items():
            if name == "is_active":
                field.widget.attrs["class"] = "form-check-input"
            else:
                css = "form-select" if isinstance(field.widget, (forms.Select, forms.SelectMultiple)) else "form-control"
                field.widget.attrs.setdefault("class", css)

    def clean(self):
        cleaned_data = super().clean()
        course = cleaned_data.get("course")
        trainer = cleaned_data.get("trainer")
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        start_date = cleaned_data.get("start_date")
        name = cleaned_data.get("name")

        if course:
            # Check duplicate by same Course, Trainer, Timing, and Start Date
            dup_qs = Batch.objects.filter(
                course=course,
                trainer=trainer,
                start_time=start_time,
                end_time=end_time,
                start_date=start_date,
            )
            if self.instance and self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)

            if dup_qs.exists():
                existing = dup_qs.first()
                t_str = existing.timing_display
                date_str = existing.start_date.strftime("%d-%m-%Y") if existing.start_date else "N/A"
                tr_str = existing.trainer.name if existing.trainer else "No Trainer"
                raise forms.ValidationError(
                    f"Duplicate Batch Detected! A batch '{existing.name}' already exists in database with the same Course ({course.name}), Trainer ({tr_str}), Timing ({t_str}), and Start Date ({date_str}). Please modify the timing, date, or select the existing batch."
                )

        return cleaned_data


class LeadStageForm(forms.ModelForm):
    class Meta:
        model = LeadStage
        fields = ["name", "order", "is_active"]



class FlexibleTimeField(forms.Field):
    """TimeField that gracefully handles 12-hour AM/PM formats ('01:00 PM', '1:00 PM', '01:00 pm'), 24-hour formats ('13:00', '13:00:00'), or raw valid strings without raising validation error."""
    def to_python(self, value):
        if value in (None, '', '—', '-', 'None'):
            return None
        if isinstance(value, datetime):
            return value.time()
        import datetime as dt
        if isinstance(value, dt.time):
            return value
        
        val_str = str(value).strip()
        # Try standard formats
        for fmt in ('%H:%M:%S', '%H:%M', '%I:%M %p', '%I:%M%p', '%I:%M:%S %p', '%I:%M:%S%p', '%I:%M %P', '%I:%M%P'):
            try:
                return datetime.strptime(val_str, fmt).time()
            except (ValueError, TypeError):
                pass
        
        # If parsing as standard time fails, extract hour/min/ampm with regex
        match = re.match(r'^(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?$', val_str, re.IGNORECASE)
        if match:
            h, m, s, ampm = match.groups()
            h, m = int(h), int(m)
            s = int(s) if s else 0
            if ampm:
                ampm = ampm.lower()
                if ampm == 'pm' and h < 12:
                    h += 12
                elif ampm == 'am' and h == 12:
                    h = 0
            if 0 <= h <= 23 and 0 <= m <= 59:
                return dt.time(h, m, s)
        
        # If still cannot parse into a dt.time, return None instead of blocking form save
        return None

class NonStrictChoiceField(forms.ChoiceField):
    """ChoiceField that renders options in <select> dropdown while allowing any value without validation error."""
    def validate(self, value):
        if self.required and not value:
            raise forms.ValidationError(self.error_messages['required'], code='required')

class HospitalLeadForm(forms.ModelForm):
    # Medical & Demographic Fields - using NonStrictChoiceField so choices render in <select> dropdowns and any custom/dynamic value is accepted
    gender = NonStrictChoiceField(choices=[], required=False)
    age = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=125,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "min": "0",
            "max": "125",
            "step": "1",
            "inputmode": "numeric",
            "placeholder": "e.g. 35",
            "oninput": "this.value=this.value.replace(/[^0-9]/g,'')",
        })
    )
    department = NonStrictChoiceField(choices=[], required=False)
    doctor = NonStrictChoiceField(choices=[], required=False)
    hospital_branch = NonStrictChoiceField(choices=[], required=False)
    disease = NonStrictChoiceField(choices=[], required=False)
    appointment_status = NonStrictChoiceField(choices=[], required=False)
    appo_booked_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    appointment_time = FlexibleTimeField(widget=forms.TextInput(attrs={"type": "text", "class": "form-control time-mask-input custom-12h-time-input", "placeholder": "hh:mm AM/PM"}), required=False)
    followup_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    followup_time = FlexibleTimeField(widget=forms.TextInput(attrs={"type": "text", "class": "form-control time-mask-input custom-12h-time-input", "placeholder": "hh:mm AM/PM"}), required=False)
    followup_remark = forms.CharField(widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Enter patient remarks or follow-up notes..."}), required=False, label="Follow-up Remark")
    visit_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    priority = NonStrictChoiceField(choices=[], required=False)
    # Location & Comments
    location = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={"class": "form-control district-search-input", "placeholder": "Search district / city...", "autocomplete": "off"}))
    comments = forms.CharField(widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Enter patient notes, summary, or comments..."}), required=False, label="Comments / Notes")
    
    # Custom Overrides for System Fields
    deal_status = NonStrictChoiceField(choices=[], required=False)
    campaign = NonStrictChoiceField(choices=[], required=False)
    lead_source = NonStrictChoiceField(choices=[], required=False)
    
    cancellation_reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Enter reason for cancellation / not interested..."}), required=False, label="Reason for Cancellation / Not Interested")
    
    # IPD Admission & Booking Fields
    ipd_doctor = NonStrictChoiceField(choices=[], required=False)
    ipd_from_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    ipd_from_time = FlexibleTimeField(widget=forms.TextInput(attrs={"type": "text", "class": "form-control time-mask-input custom-12h-time-input", "placeholder": "hh:mm AM/PM"}), required=False)
    ipd_to_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)

    # Billing & ID
    uhid_id_no = forms.CharField(max_length=100, required=False, label="UHID ID NO")
    ipd_no = forms.CharField(max_length=100, required=False, label="IPD NO")
    pharmacy_bill = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.TextInput(attrs={
            "class": "form-control integer-only-input",
            "placeholder": "0",
            "inputmode": "numeric",
            "pattern": "[0-9]*",
            "oninput": "this.value = this.value.replace(/[^0-9]/g, '');",
        })
    )
    opd_bill = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.TextInput(attrs={
            "class": "form-control integer-only-input",
            "placeholder": "0",
            "inputmode": "numeric",
            "pattern": "[0-9]*",
            "oninput": "this.value = this.value.replace(/[^0-9]/g, '');",
        })
    )
    ipd_bill = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.TextInput(attrs={
            "class": "form-control integer-only-input",
            "placeholder": "0",
            "inputmode": "numeric",
            "pattern": "[0-9]*",
            "oninput": "this.value = this.value.replace(/[^0-9]/g, '');",
        })
    )
    investigation_bill = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.TextInput(attrs={
            "class": "form-control integer-only-input",
            "placeholder": "0",
            "inputmode": "numeric",
            "pattern": "[0-9]*",
            "oninput": "this.value = this.value.replace(/[^0-9]/g, '');",
        })
    )
    investigation = forms.CharField(max_length=255, required=False)
    total = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.TextInput(attrs={
            "class": "form-control fw-bold text-success integer-only-input",
            "placeholder": "0",
            "readonly": "readonly",
        })
    )
    payment_remarks = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Enter billing / payment notes..."}),
        required=False,
        label="Payment Remarks"
    )
    
    # Remarks Tracking
    calling_date_remark_1 = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    remark_1 = forms.CharField(widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Enter payment remarks / notes..."}), required=False, label="Payment Remarks")
    
    calling_date_remark_2 = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    calling_time_remark_2 = FlexibleTimeField(widget=forms.TimeInput(attrs={"type": "time"}), required=False)
    remark_2 = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)
    
    calling_date_remark_3 = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    remark_3 = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    class Meta:
        model = Lead
        fields = [
            "name", "mobile", "location", 
            "source_category", "assigned_to", "intent_level", "notes"
        ]
        widgets = {
            "mobile": forms.TextInput(attrs={
                "class": "form-control",
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit mobile number",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            }),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        self.current_user = user
        super().__init__(*args, **kwargs)
        
        cd = (self.instance.custom_data or {}) if (self.instance and self.instance.pk) else {}
        # Load JSON fields into form
        if self.instance and self.instance.pk:
            for field in ['gender', 'age', 'department', 'doctor', 'hospital_branch', 'disease', 'appointment_status', 'appo_booked_date', 'appointment_time', 'ipd_doctor', 'ipd_from_date', 'ipd_from_time', 'ipd_to_date', 'followup_date', 'followup_time', 'followup_remark', 'visit_date', 'priority', 'uhid_id_no', 'ipd_no', 'pharmacy_bill', 'opd_bill', 'ipd_bill', 'investigation_bill', 'investigation', 'total', 'payment_remarks', 'calling_date_remark_1', 'remark_1', 'calling_date_remark_2', 'calling_time_remark_2', 'remark_2', 'calling_date_remark_3', 'remark_3', 'deal_status', 'campaign', 'lead_source', 'comments', 'location', 'cancellation_reason']:
                if field in cd and field in self.fields:
                    self.fields[field].initial = cd[field]

            # Fallback for hospital_branch / disease synonyms
            if not self.fields['hospital_branch'].initial:
                self.fields['hospital_branch'].initial = cd.get('branch') or cd.get('dyn_hospital_branch') or cd.get('dyn_branch')
            if not self.fields['disease'].initial:
                self.fields['disease'].initial = cd.get('dyn_disease')

            # In billing section, ensure Payment Remarks / remark_1 loads specific payment remark (from billing history or payment_remarks)
            billing_history = cd.get('billing_history', [])
            if billing_history and isinstance(billing_history, list):
                last_b = billing_history[-1]
                if isinstance(last_b, dict) and last_b.get('remark'):
                    self.fields['payment_remarks'].initial = last_b.get('remark')
                    self.fields['remark_1'].initial = last_b.get('remark')
            elif cd.get('payment_remarks'):
                self.fields['payment_remarks'].initial = cd.get('payment_remarks')
                self.fields['remark_1'].initial = cd.get('payment_remarks')
            
            # Load Campaign from Model ForeignKey or custom_data
            if not self.fields['campaign'].initial:
                if self.instance.campaign:
                    self.fields['campaign'].initial = self.instance.campaign.name
                elif self.instance.original_campaign:
                    self.fields['campaign'].initial = self.instance.original_campaign.name
                elif cd.get('campaign'):
                    self.fields['campaign'].initial = cd.get('campaign')

            # Load Lead Source from Model ForeignKey or custom_data
            if not self.fields['lead_source'].initial:
                if self.instance.lead_source:
                    self.fields['lead_source'].initial = self.instance.lead_source.name
                elif self.instance.original_lead_source:
                    self.fields['lead_source'].initial = self.instance.original_lead_source.name
                elif cd.get('lead_source'):
                    self.fields['lead_source'].initial = cd.get('lead_source')
                elif cd.get('source'):
                    self.fields['lead_source'].initial = cd.get('source')

            # Load Location from Lead.location / Lead.city if not set
            if not self.fields['location'].initial:
                loc_val = self.instance.location or self.instance.city or cd.get('city') or cd.get('location')
                if loc_val:
                    self.fields['location'].initial = loc_val

            # If comments not in custom_data, load from instance.notes
            if not self.fields['comments'].initial and self.instance.notes:
                self.fields['comments'].initial = self.instance.notes
            
            # If appointment is booked/approved/scheduled/completed or payment done, ensure appointment_status reflects proper stage
            curr_st = str(self.fields['appointment_status'].initial or cd.get('appointment_status') or '').strip().upper()
            from leads.models import Appointment
            has_appt = Appointment.objects.filter(lead=self.instance).exists()
            if 'CONSULT' in curr_st:
                self.fields['appointment_status'].initial = 'Consultation Booking'
            elif has_appt or any(k in curr_st for k in ['RESCHEDULE', 'COMPLET', 'PAYMENT', 'CONFIRM', 'APPROVED', 'SCHEDULED', 'BOOK', 'OPD']):
                self.fields['appointment_status'].initial = 'Appointment Booking'

            # If appointment_time is not in custom_data, load from Appointment relation
            if not self.fields['appointment_time'].initial:
                apt = Appointment.objects.filter(lead=self.instance).order_by('-id').first()
                if apt and apt.appointment_time:
                    self.fields['appointment_time'].initial = apt.appointment_time.strftime('%H:%M')
                elif apt and apt.appointment_date:
                    self.fields['appo_booked_date'].initial = apt.appointment_date

        # Restrict assignment: Only Admin and Manager can choose Lead Owner / Assignee.
        # Lead Attendants are locked to their own user account.
        user_biz = getattr(user, "business", None) if user else None
        if "intent_level" in self.fields:
            self.fields["intent_level"].widget.attrs.update({"class": "form-select no-tom-select"})
            self.fields["intent_level"].label = "Lead Intent Level"
        if "assigned_to" in self.fields:
            self.fields["assigned_to"].label = "Assign To / Lead Owner"
            self.fields["assigned_to"].widget.attrs.update({"class": "form-select"})
            if user and user_biz:
                self.fields["assigned_to"].queryset = User.objects.filter(
                    hospital=user_biz,
                    role=User.Role.LEAD_ATTENDENT,
                    is_active=True,
                    is_approved=True
                ).order_by("first_name", "username")
            else:
                self.fields["assigned_to"].queryset = User.objects.filter(
                    role=User.Role.LEAD_ATTENDENT,
                    is_active=True,
                    is_approved=True
                ).order_by("first_name", "username")
            self.fields["assigned_to"].empty_label = "-- Select Telecaller --"
            
            is_manager_or_admin = user and (user.role in [User.Role.SUPER_ADMIN, User.Role.ADMIN, User.Role.MANAGER] or user.can_assign_leads or user.is_superuser)
            if not is_manager_or_admin:
                # Lock to current user
                self.fields["assigned_to"].initial = user.pk if user else None
                self.fields["assigned_to"].disabled = True
            else:
                if not self.instance.pk and user and user.role == User.Role.LEAD_ATTENDENT:
                    self.fields["assigned_to"].initial = user.pk
                
        # Populate Master Data dropdowns dynamically
        from leads.models import MasterGroup, MasterItem
        from django.db.models import Q
        
        def get_tenant_items(group_name):
            try:
                group = MasterGroup.objects.filter(name__iexact=group_name).first()
                if not group:
                    return []
                items = group.items.filter(is_active=True)
                if user and user_biz:
                    # Filter by business or universal items
                    items = items.filter(Q(hospital=user_biz) | Q(hospital__isnull=True))
                return list(items.values_list("name", "name"))
            except Exception as ex:
                print(f"Error loading {group_name}: {ex}")
                return []
        
        try:
            # location is now standard searchable district input
            # 1. Departments filtered by Branch if available
            from leads.models import HospitalDepartment, HospitalDoctor, HospitalBranch, HospitalDisease
            init_branch = cd.get("hospital_branch") or cd.get("branch")
            dept_qs = HospitalDepartment.objects.filter(is_active=True)
            if user and user_biz:
                dept_qs = dept_qs.filter(hospital=user_biz)
            if init_branch:
                dept_qs = dept_qs.filter(branches__name__iexact=str(init_branch))

            model_depts = [(d.name, d.name) for d in dept_qs]
            master_depts = get_tenant_items("Departments") if not init_branch else []
            
            all_dept_names = set()
            combined_depts = []
            for d_val, d_lbl in (model_depts + master_depts):
                if d_val and d_val.lower() not in all_dept_names:
                    all_dept_names.add(d_val.lower())
                    combined_depts.append((d_val, d_lbl))

            if init_branch:
                self.fields["department"].choices = [("", "-- Select Department --")] + combined_depts
            else:
                self.fields["department"].choices = [("", "-- Select Hospital Branch First --")] + combined_depts
            
            # 2. Doctors from HospitalDoctor model filtered by Department
            init_dept = self.fields.get("department") and self.fields["department"].initial
            hdoc_qs = HospitalDoctor.objects.filter(is_active=True).filter(Q(user__isnull=True) | Q(user__is_active=True))
            if user and user_biz:
                hdoc_qs = hdoc_qs.filter(hospital=user_biz)
            if init_dept:
                hdoc_qs = hdoc_qs.filter(models.Q(departments__name__iexact=str(init_dept)) | models.Q(department__name__iexact=str(init_dept)))
            
            model_doctors = [(doc.name, f"Dr. {doc.name}" if not doc.name.lower().startswith("dr") else doc.name) for doc in hdoc_qs]

            registered_doctor_qs = User.objects.filter(role=User.Role.DOCTOR, is_active=True)
            if user and user_biz:
                registered_doctor_qs = registered_doctor_qs.filter(hospital=user_biz)
            registered_doctors = []
            for doc in registered_doctor_qs:
                doc_display = doc.get_full_name().strip() or doc.username
                registered_doctors.append((doc_display, f"Dr. {doc_display}" if not doc_display.lower().startswith("dr") else doc_display))

            master_doctors = get_tenant_items("Doctors") if not init_dept else []
                
            # Merge and deduplicate choices preserving order
            all_doc_names = set()
            combined_doctors = []
            for doc_val, doc_lbl in (model_doctors + (registered_doctors if not init_dept else []) + master_doctors):
                if doc_val and doc_val.lower() not in all_doc_names:
                    all_doc_names.add(doc_val.lower())
                    combined_doctors.append((doc_val, doc_lbl))
                    
            init_doc = self.fields.get("doctor") and self.fields["doctor"].initial
            if init_doc:
                clean_init_doc = str(init_doc).strip()
                if clean_init_doc.lower() not in all_doc_names:
                    lbl = f"Dr. {clean_init_doc}" if not clean_init_doc.lower().startswith("dr") else clean_init_doc
                    combined_doctors.insert(0, (clean_init_doc, lbl))

            if init_dept:
                self.fields["doctor"].choices = [("", "-- Select Doctor --")] + combined_doctors
            else:
                self.fields["doctor"].choices = [("", "-- Select Department First --")] + combined_doctors

            if "ipd_doctor" in self.fields:
                self.fields["ipd_doctor"].choices = [("", "-- Select Doctor --")] + combined_doctors

            # -------------------------------------------------------------------
            # UNIFIED OPTIONS RESOLVER:
            # When options are configured in LeadCustomField (Edit Form Field),
            # use strictly those options. Falls back to MasterItem only if not configured.
            # -------------------------------------------------------------------
            from leads.models import LeadCustomField, Campaign, LeadSource
            def get_field_options(field_name, master_group_name, fallback_default_prompt):
                # For Campaign: strictly source from active Campaign model objects for this business
                if field_name == "campaign":
                    camp_qs = Campaign.objects.filter(is_active=True)
                    if user and user_biz:
                        camp_qs = camp_qs.filter(Q(hospital=user_biz) | Q(hospital__isnull=True))
                    results = []
                    seen = set()
                    for c in camp_qs.order_by("name"):
                        c_name = c.name.strip()
                        if c_name and c_name.lower() not in seen:
                            seen.add(c_name.lower())
                            results.append((c_name, c_name))
                    return results

                # 1. If configured in Form Field settings, use strictly configured options
                cf_obj = LeadCustomField.objects.filter(hospital=user_biz, name=field_name).first() if (user and user_biz) else None
                if cf_obj and cf_obj.get_options_list():
                    results = [(opt.strip(), opt.strip()) for opt in cf_obj.get_options_list() if opt.strip()]
                    return results

                # 2. Fallback to MasterItem group entries
                return get_tenant_items(master_group_name)

            self.fields["gender"].choices = [("", "-- Select Gender --")] + get_field_options("gender", "Genders", "-- Select Gender --")
            self.fields["priority"].choices = [("", "-- Select Priority --")] + get_field_options("priority", "Priorities", "-- Select Priority --")
            # Hospital Stages for Lead Stage dropdown
            from leads.models import LeadStage
            hosp_stages_qs = LeadStage.objects.filter(is_active=True)
            if user and user_biz:
                hosp_stages_qs = hosp_stages_qs.filter(hospital=user_biz)
            else:
                hosp_stages_qs = hosp_stages_qs.filter(business_type='HOSPITAL')
            
            seen_stage_names = set()
            stage_choices = []
            is_telecaller = user and (user.role == User.Role.LEAD_ATTENDENT)
            is_new_lead = not (self.instance and self.instance.pk)

            for st in hosp_stages_qs.order_by('order', 'id'):
                s_name = (st.name or '').strip()
                if not s_name:
                    continue
                # Exclude any stage containing Approval Pending
                if 'approval pending' in s_name.lower():
                    continue
                # For telecallers adding a new lead, Fresh stage should be excluded since the lead is directly assigned to them
                if (is_telecaller or is_new_lead) and s_name.lower() in ['fresh', 'new']:
                    continue
                # Rename Appointment - Confirmed to Appointment Booking
                if s_name.lower() in ['appointment - confirmed', 'appointment confirmed']:
                    s_name = 'Appointment Booking'
                if s_name.lower() not in seen_stage_names:
                    seen_stage_names.add(s_name.lower())
                    stage_choices.append((s_name, s_name))
            
            curr_appt = self.fields["appointment_status"].initial
            if curr_appt:
                curr_clean = str(curr_appt).strip()
                if 'approval pending' not in curr_clean.lower():
                    if curr_clean.lower() in ['appointment - confirmed', 'appointment confirmed']:
                        curr_clean = 'Appointment Booking'
                    if (is_telecaller or is_new_lead) and curr_clean.lower() in ['fresh', 'new']:
                        curr_clean = 'Assigned'
                    if curr_clean.lower() not in seen_stage_names:
                        stage_choices.insert(0, (curr_clean, curr_clean))
            elif is_telecaller or is_new_lead:
                # Default new lead created by telecaller to 'Assigned'
                self.fields["appointment_status"].initial = 'Assigned'

            self.fields["appointment_status"].choices = [("", "-- Select Stage --")] + stage_choices
            self.fields["deal_status"].choices = [("", "-- Select Deal Status --")] + get_field_options("deal_status", "Deal Statuses", "-- Select Deal Status --")

            master_campaigns = get_field_options("campaign", "Campaigns", "-- Select Campaign --")
            master_sources = get_field_options("lead_source", "Lead Sources", "-- Select Lead Source --")
            
            # Ensure current initial value is preserved ONLY if editing an existing instance
            curr_camp = self.fields["campaign"].initial
            camp_dict = {c[0].lower(): c for c in master_campaigns}
            if self.instance and self.instance.pk and curr_camp and str(curr_camp).lower() not in camp_dict:
                master_campaigns.insert(0, (str(curr_camp), str(curr_camp)))

            curr_src = self.fields["lead_source"].initial
            src_dict = {s[0].lower(): s for s in master_sources}
            if curr_src and str(curr_src).lower() not in src_dict:
                master_sources.insert(0, (str(curr_src), str(curr_src)))

            # location is now standard searchable district input
            self.fields["campaign"].choices = [("", "-- Select Campaign --")] + master_campaigns
            self.fields["lead_source"].choices = [("", "-- Select Lead Source --")] + master_sources

            # Populate Hospital Branch choices
            b_qs = HospitalBranch.objects.filter(is_active=True)
            if user and user_biz:
                b_qs = b_qs.filter(hospital=user_biz)

            # If user is a telecaller/employee with specific assigned branches, restrict choices to those branches
            user_assigned_branches = []
            if user:
                if hasattr(user, 'assigned_branches') and user.assigned_branches.exists():
                    user_assigned_branches = list(user.assigned_branches.filter(is_active=True))
                elif getattr(user, 'branch', None):
                    user_assigned_branches = [user.branch]

            if user_assigned_branches and user.role not in [getattr(user.__class__.Role, 'SUPER_ADMIN', 'SUPER_ADMIN'), getattr(user.__class__.Role, 'ADMIN', 'ADMIN')]:
                b_choices = [(b.name, b.name) for b in user_assigned_branches]
                if len(user_assigned_branches) == 1:
                    self.fields["hospital_branch"].choices = b_choices
                    self.fields["hospital_branch"].initial = user_assigned_branches[0].name
                else:
                    self.fields["hospital_branch"].choices = [("", "-- Select Hospital Branch --")] + b_choices
                    if not self.fields["hospital_branch"].initial:
                        self.fields["hospital_branch"].initial = user_assigned_branches[0].name
            else:
                self.fields["hospital_branch"].choices = [("", "-- Select Hospital Branch --")] + [(b.name, b.name) for b in b_qs]
                if not self.fields["hospital_branch"].initial and user and getattr(user, 'branch', None):
                    self.fields["hospital_branch"].initial = user.branch.name

            # Populate Disease choices
            dis_qs = HospitalDisease.objects.filter(is_active=True)
            if user and user_biz:
                dis_qs = dis_qs.filter(hospital=user_biz)
            if init_dept:
                dis_qs = dis_qs.filter(department__name__iexact=str(init_dept))
                self.fields["disease"].choices = [("", "-- Select Disease / Condition --")] + [(dis.name, dis.name) for dis in dis_qs]
            else:
                self.fields["disease"].choices = [("", "-- Select Department First --")] + [(dis.name, f"{dis.name} ({dis.department.name})" if dis.department else dis.name) for dis in dis_qs]
        except Exception as e:
            import traceback
            traceback.print_exc()

        if "source_category" in self.fields:
            self.fields["source_category"].queryset = SourceCategory.objects.filter(is_active=True).order_by("order", "name")

        if "assigned_to" in self.fields:
            if user and user.role == User.Role.LEAD_ATTENDENT:
                self.fields["assigned_to"].queryset = User.objects.filter(pk=user.pk)
                self.fields["assigned_to"].empty_label = None
                self.fields["assigned_to"].initial = user
            elif user and user_biz:
                self.fields["assigned_to"].queryset = User.objects.filter(
                    hospital=user_biz,
                    role=User.Role.LEAD_ATTENDENT,
                    is_active=True,
                    is_approved=True
                ).order_by("first_name", "username")
                self.fields["assigned_to"].empty_label = "-- Select Telecaller --"
            else:
                # Global Super Admin: show active lead attendants
                self.fields["assigned_to"].queryset = User.objects.filter(
                    role=User.Role.LEAD_ATTENDENT,
                    is_active=True,
                    is_approved=True
                ).order_by("first_name", "username")
                self.fields["assigned_to"].empty_label = "-- Select Telecaller --"
            
        # Dynamically load Admin-Configured Custom Form Fields (Non-system only)
        from leads.models import LeadCustomField
        cf_qs = LeadCustomField.objects.filter(is_active=True, is_system=False)
        if user and user_biz:
            cf_qs = cf_qs.filter(hospital=user_biz)
        
        self.dynamic_custom_fields = list(cf_qs.order_by("order", "created_at"))
        for cf in self.dynamic_custom_fields:
            fname = f"dyn_{cf.name}"
            field_initial = cd.get(cf.name, "")
            
            if cf.field_type == LeadCustomField.FieldType.NUMBER:
                self.fields[fname] = forms.IntegerField(required=cf.is_required, label=cf.label, initial=field_initial or None)
            elif cf.field_type == LeadCustomField.FieldType.DECIMAL:
                self.fields[fname] = forms.DecimalField(max_digits=12, decimal_places=2, required=cf.is_required, label=cf.label, initial=field_initial or None)
            elif cf.field_type == LeadCustomField.FieldType.DATE:
                self.fields[fname] = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=cf.is_required, label=cf.label, initial=field_initial or None)
            elif cf.field_type == LeadCustomField.FieldType.TEXTAREA:
                self.fields[fname] = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=cf.is_required, label=cf.label, initial=field_initial)
            elif cf.field_type == LeadCustomField.FieldType.CHECKBOX:
                self.fields[fname] = forms.BooleanField(required=cf.is_required, label=cf.label, initial=bool(field_initial))
            elif cf.field_type == LeadCustomField.FieldType.DROPDOWN:
                if cf.name == "disease":
                    from leads.models import HospitalDisease
                    init_dept = self.fields.get("department") and self.fields["department"].initial
                    dis_qs = HospitalDisease.objects.filter(is_active=True)
                    if user and user.hospital:
                        dis_qs = dis_qs.filter(hospital=user.hospital)
                    if init_dept:
                        dis_qs = dis_qs.filter(department__name__iexact=str(init_dept))
                        opts = [("", "-- Select Disease / Condition --")] + [(dis.name, dis.name) for dis in dis_qs]
                    else:
                        opts = [("", "-- Select Department First --")] + [(dis.name, f"{dis.name} ({dis.department.name})") for dis in dis_qs]
                elif cf.name in ["hospital_branch", "branch"]:
                    from leads.models import HospitalBranch
                    b_qs = HospitalBranch.objects.filter(is_active=True)
                    if user and user.hospital:
                        b_qs = b_qs.filter(hospital=user.hospital)

                    user_assigned_branches = []
                    if user:
                        if hasattr(user, 'assigned_branches') and user.assigned_branches.exists():
                            user_assigned_branches = list(user.assigned_branches.filter(is_active=True))
                        elif getattr(user, 'branch', None):
                            user_assigned_branches = [user.branch]

                    if user_assigned_branches and user.role not in [getattr(user.__class__.Role, 'SUPER_ADMIN', 'SUPER_ADMIN'), getattr(user.__class__.Role, 'ADMIN', 'ADMIN')]:
                        b_choices = [(b.name, b.name) for b in user_assigned_branches]
                        if len(user_assigned_branches) == 1:
                            opts = b_choices
                            if not field_initial:
                                field_initial = user_assigned_branches[0].name
                        else:
                            opts = [("", f"-- Select {cf.label} --")] + b_choices
                            if not field_initial:
                                field_initial = user_assigned_branches[0].name
                    else:
                        opts = [("", f"-- Select {cf.label} --")] + [(b.name, b.name) for b in b_qs]
                        # Default branch from user profile if not already set
                        if not field_initial and user and user.branch:
                            field_initial = user.branch.name
                else:
                    opts = [("", f"-- Select {cf.label} --")] + [(opt, opt) for opt in cf.get_options_list()]
                self.fields[fname] = NonStrictChoiceField(choices=opts, required=cf.is_required, label=cf.label, initial=field_initial)
            else: # TEXT
                self.fields[fname] = forms.CharField(max_length=255, required=cf.is_required, label=cf.label, initial=field_initial)

            if cf.placeholder:
                self.fields[fname].widget.attrs["placeholder"] = cf.placeholder
            if cf.help_text:
                self.fields[fname].help_text = cf.help_text

        for name, field in self.fields.items():
            if isinstance(field, forms.BooleanField):
                field.widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
                field.widget.attrs["class"] = "form-select no-tom-select"
            else:
                field.widget.attrs.setdefault("class", "form-control")

        # Attach bound fields to dynamic_custom_fields list for direct template access
        for cf in self.dynamic_custom_fields:
            fname = f"dyn_{cf.name}"
            cf.form_field = self[fname]

        # -----------------------------------------------------------------------
        # UNIFIED DYNAMIC FORM FIELDS PIPELINE
        # Reads configuration directly from LeadCustomField DB table
        # -----------------------------------------------------------------------
        all_ordered_items = []
        
        # Load all active fields for this business
        if user and user_biz:
            configured_fields = LeadCustomField.objects.filter(hospital=user_biz, is_active=True).order_by('order', 'id')
        else:
            # Global Super Admin: show all configured fields (no business restriction)
            configured_fields = LeadCustomField.objects.filter(is_active=True).order_by('order', 'id')
            
        # Note: Hospital Branch, Department, Doctor, and Disease are rendered dynamically in the dedicated Booking Section
        booking_specific_keys = {"hospital_branch", "branch", "department", "doctor", "disease"}
        filtered_ordered_items = []

        for fld in configured_fields:
            clean_name = fld.name.strip().lower()
            if clean_name in booking_specific_keys:
                continue

            if fld.is_system:
                # Update standard field label / required / placeholder if overridden
                if fld.name in self.fields:
                    if fld.label:
                        self.fields[fld.name].label = fld.label
                    self.fields[fld.name].required = fld.is_required
                    if fld.placeholder and hasattr(self.fields[fld.name].widget, 'attrs'):
                        self.fields[fld.name].widget.attrs['placeholder'] = fld.placeholder
                    filtered_ordered_items.append({
                        "type": "standard",
                        "key": fld.name,
                        "order": fld.order,
                        "is_required": fld.is_required,
                    })
            else:
                fld.form_field = self[f"dyn_{fld.name}"]
                filtered_ordered_items.append({
                    "type": "custom",
                    "key": f"dyn_{fld.name}",
                    "order": fld.order,
                    "cf": fld,
                    "is_required": fld.is_required,
                })

        all_ordered_items = filtered_ordered_items

        # Fallback if DB not yet initialized: keep default standard sequence (Location -> Lead Source -> Campaign -> Appointment Status)
        if not all_ordered_items:
            base_standard_fields = [
                {"type": "standard", "key": "name", "order": 1},
                {"type": "standard", "key": "mobile", "order": 2},
                {"type": "standard", "key": "age", "order": 3},
                {"type": "standard", "key": "gender", "order": 4},
                {"type": "standard", "key": "comments", "order": 5},
                {"type": "standard", "key": "location", "order": 6},
                {"type": "standard", "key": "lead_source", "order": 7},
                {"type": "standard", "key": "campaign", "order": 8},
                {"type": "standard", "key": "appointment_status", "order": 9},
            ]
            all_ordered_items = base_standard_fields

        # Group fields into rows (Row-by-Row Pairing) so left and right fields remain strictly aligned
        self.field_rows = []
        for i in range(0, len(all_ordered_items), 2):
            left_item = all_ordered_items[i]
            right_item = all_ordered_items[i + 1] if i + 1 < len(all_ordered_items) else None
            self.field_rows.append({
                "left": left_item,
                "right": right_item
            })

        # Backward compatibility
        self.left_column_fields = [r["left"] for r in self.field_rows if r["left"]]
        self.right_column_fields = [r["right"] for r in self.field_rows if r["right"]]

        if "mobile" in self.fields:
            self.fields["mobile"].widget.attrs.update({
                "maxlength": "10",
                "minlength": "10",
                "pattern": "^[0-9]{10}$",
                "inputmode": "numeric",
                "placeholder": "10-digit mobile number",
                "oninput": "this.value=this.value.replace(/[^0-9]/g,'').slice(0,10)",
            })

    def clean_mobile(self):
        mobile = self.cleaned_data.get("mobile", "")
        if mobile:
            digits = re.sub(r"\D", "", str(mobile))
            if len(digits) == 12 and digits.startswith("91"):
                digits = digits[2:]
            elif len(digits) == 11 and digits.startswith("0"):
                digits = digits[1:]
            if len(digits) != 10:
                raise forms.ValidationError("Mobile number must be exactly 10 digits.")
            return digits
        return mobile

    def clean_uhid_id_no(self):
        uhid = (self.cleaned_data.get("uhid_id_no") or "").strip()
        if uhid:
            # Check duplicate UHID in non-archived leads of the same business (or global)
            from django.db.models import Q
            qs = Lead.objects.filter(is_archived=False)
            lead_biz = getattr(self.instance, 'business', None) if self.instance else None
            curr_biz = getattr(self.current_user, 'business', None) if self.current_user else None
            if lead_biz:
                qs = qs.filter(hospital=lead_biz)
            elif curr_biz:
                qs = qs.filter(hospital=curr_biz)

            # Exclude current lead instance if editing
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)

            # Query JSON field custom_data for matching uhid_id_no
            duplicate_lead = qs.filter(
                Q(custom_data__uhid_id_no__iexact=uhid) |
                Q(custom_data__uhid_no__iexact=uhid)
            ).first()

            if duplicate_lead:
                dup_name = duplicate_lead.name or "Unknown Patient"
                dup_code = duplicate_lead.lead_code or f"#{duplicate_lead.pk}"
                raise forms.ValidationError(
                    f"UHID '{uhid}' is already assigned to patient {dup_name} ({dup_code}). Please enter a unique UHID."
                )
        return uhid

    def clean_age(self):
        age = self.cleaned_data.get("age")
        if age is not None:
            if age < 0 or age > 125:
                raise forms.ValidationError("Please enter a valid positive age (0-125).")
        return age

    def clean_opd_bill(self):
        val = self.cleaned_data.get("opd_bill")
        if val is not None and val < 0:
            raise forms.ValidationError("OPD Bill cannot be negative.")
        return val

    def clean_pharmacy_bill(self):
        val = self.cleaned_data.get("pharmacy_bill")
        if val is not None and val < 0:
            raise forms.ValidationError("Pharmacy Bill cannot be negative.")
        return val

    def clean_total(self):
        val = self.cleaned_data.get("total")
        if val is not None and val < 0:
            raise forms.ValidationError("Total Bill cannot be negative.")
        return val

    def clean(self):
        cleaned_data = super().clean()
        
        # Check if lead is marked as Cancelled or Not Interested
        appo_st = str(cleaned_data.get("appointment_status") or self.data.get("appointment_status") or "").strip().lower()
        deal_st = str(cleaned_data.get("deal_status") or self.data.get("deal_status") or "").strip().lower()
        is_cancelled = ("cancel" in appo_st or "not int" in appo_st or "cancel" in deal_st or "lost" in deal_st)
        
        # Check if branch transfer is requested
        is_branch_transfer = (self.data.get("is_branch_transfer") == "1")
        target_branch = (self.data.get("transfer_target_branch") or "").strip()
        
        if is_cancelled:
            # Clear all non-critical field validation errors
            reason = (cleaned_data.get("cancellation_reason") or self.data.get("cancellation_reason") or "").strip()
            if not reason:
                self.add_error("cancellation_reason", "Please provide a reason for cancelling or marking this lead as Not Interested.")
            # Clear other field errors except cancellation_reason, name and mobile
            for field in list(self.errors.keys()):
                if field not in ("cancellation_reason", "name", "mobile", "__all__"):
                    del self.errors[field]
            return cleaned_data

        if is_branch_transfer:
            if not target_branch:
                self.add_error(None, "Please select the target branch for transferring this lead.")
            # Clear other non-critical errors during branch transfer
            for field in list(self.errors.keys()):
                if field not in ("name", "mobile", "__all__"):
                    del self.errors[field]
            return cleaned_data

        # Sync Hospital Branch between standard field and dynamic custom field
        b_val = (cleaned_data.get("hospital_branch") or 
                 cleaned_data.get("dyn_hospital_branch") or 
                 cleaned_data.get("dyn_branch") or 
                 self.data.get("hospital_branch") or 
                 self.data.get("dyn_hospital_branch") or 
                 self.data.get("dyn_branch") or "").strip()
        
        # If branch is not explicitly provided in form, auto-default from user's branch or existing lead data
        if not b_val:
            if self.current_user and getattr(self.current_user, 'branch', None):
                b_val = self.current_user.branch.name
            elif self.instance and self.instance.pk:
                cd_inst = self.instance.custom_data or {}
                b_val = cd_inst.get('hospital_branch') or cd_inst.get('branch') or cd_inst.get('dyn_hospital_branch') or ""
            curr_biz = getattr(self.current_user, 'business', None) if self.current_user else None
            if not b_val and curr_biz:
                first_b = HospitalBranch.objects.filter(hospital=curr_biz, is_active=True).first()
                if first_b:
                    b_val = first_b.name

        if b_val:
            cleaned_data["hospital_branch"] = b_val
            if "dyn_hospital_branch" in self.fields:
                cleaned_data["dyn_hospital_branch"] = b_val
            if "dyn_branch" in self.fields:
                cleaned_data["dyn_branch"] = b_val
            # Remove any required validation errors if branch is filled
            if "dyn_hospital_branch" in self.errors:
                del self.errors["dyn_hospital_branch"]
            if "dyn_branch" in self.errors:
                del self.errors["dyn_branch"]
            if "hospital_branch" in self.errors:
                del self.errors["hospital_branch"]

        # Determine if booking/appointment is being scheduled
        appo_st_raw = str(cleaned_data.get("appointment_status") or self.data.get("appointment_status") or "").strip().upper()
        appo_dt_raw = cleaned_data.get("appo_booked_date") or self.data.get("appo_booked_date")
        is_booking_active = ("BOOK" in appo_st_raw) or bool(appo_dt_raw)

        # If booking is NOT active, hospital_branch, department, doctor, disease should never raise required field errors
        if not is_booking_active:
            for b_field in ["hospital_branch", "dyn_hospital_branch", "dyn_branch", "department", "dyn_department", "doctor", "dyn_doctor", "disease", "dyn_disease"]:
                if b_field in self.errors:
                    del self.errors[b_field]

        fu_date = cleaned_data.get("followup_date")
        fu_time = cleaned_data.get("followup_time")

        # When booking an appointment, follow-up date/time is NOT required; only validate follow-up when explicitly adding a follow-up
        if fu_date and not is_booking_active:
            today = timezone.localdate()
            is_existing_lead = bool(self.instance and self.instance.pk)
            # If creating a new lead or if follow-up date was changed to a past date
            if not is_existing_lead:
                if fu_date < today:
                    self.add_error("followup_date", "Follow-up date cannot be in the past.")
                elif fu_date == today and fu_time:
                    now_time = timezone.localtime().time()
                    if fu_time < now_time:
                        self.add_error("followup_time", f"Follow-up time cannot be in the past (Current time is {now_time.strftime('%I:%M %p')}). Please select an upcoming time.")

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        cd = instance.custom_data or {}
        
        is_manager_or_admin = self.current_user and (self.current_user.role in [User.Role.SUPER_ADMIN, User.Role.ADMIN, User.Role.MANAGER] or self.current_user.can_assign_leads)
        if not is_manager_or_admin and self.current_user:
            instance.assigned_to = self.current_user

        # Intelligently split and save standard location into City, State, and Location columns
        loc_val = self.cleaned_data.get('location')
        if loc_val:
            loc_str = str(loc_val).strip()
            instance.location = loc_str
            if "," in loc_str:
                parts = [p.strip() for p in loc_str.split(",", 1)]
                instance.city = parts[0]
                instance.state = parts[1]
            else:
                instance.city = loc_str
            
        # Extract custom fields
        custom_fields = ['location', 'gender', 'age', 'department', 'doctor', 'appointment_status', 'priority', 'uhid_id_no', 'ipd_no', 'pharmacy_bill', 'opd_bill', 'investigation', 'total', 'payment_remarks', 'remark_1', 'remark_2', 'remark_3', 'deal_status', 'campaign', 'lead_source', 'comments']
        custom_fields = ['location', 'gender', 'age', 'department', 'doctor', 'hospital_branch', 'disease', 'appointment_status', 'priority', 'uhid_id_no', 'ipd_no', 'pharmacy_bill', 'opd_bill', 'investigation', 'total', 'payment_remarks', 'remark_1', 'remark_2', 'remark_3', 'deal_status', 'campaign', 'lead_source', 'comments', 'cancellation_reason']
        date_time_fields = ['appo_booked_date', 'appointment_time', 'followup_date', 'followup_time', 'visit_date', 'calling_date_remark_1', 'calling_date_remark_2', 'calling_time_remark_2', 'calling_date_remark_3']
        
        # Save comments into instance.notes as well
        if self.cleaned_data.get('comments'):
            instance.notes = self.cleaned_data.get('comments')
        elif self.cleaned_data.get('notes'):
            instance.notes = self.cleaned_data.get('notes')
        
        is_existing_lead = bool(self.instance and self.instance.pk)
        for field in custom_fields:
            val = self.cleaned_data.get(field)
            if val is not None and str(val).strip() != "":
                # Convert Decimals to string for JSON
                cd[field] = str(val) if isinstance(val, (int, float)) or hasattr(val, 'quantize') else val
            elif not is_existing_lead:
                # Only pop/remove when creating a brand new lead; never wipe out previously saved values on existing lead
                cd.pop(field, None)

        # Explicitly ensure hospital_branch and disease are saved to custom_data (supporting synonyms)
        dis_val = self.cleaned_data.get('disease') or self.cleaned_data.get('dyn_disease') or self.data.get('disease') or self.data.get('dyn_disease')
        other_dis = (self.data.get('other_disease_text') or '').strip()
        if dis_val and str(dis_val).strip().lower() == 'other' and other_dis:
            cd['disease'] = other_dis
        elif dis_val and str(dis_val).strip():
            cd['disease'] = str(dis_val).strip()

        branch_val = self.cleaned_data.get('hospital_branch') or self.cleaned_data.get('dyn_hospital_branch') or self.cleaned_data.get('dyn_branch') or self.data.get('hospital_branch') or self.data.get('dyn_hospital_branch') or self.data.get('dyn_branch')
        if branch_val and str(branch_val).strip():
            cd['hospital_branch'] = str(branch_val).strip()
            cd['branch'] = str(branch_val).strip()

        # Sync payment_remarks with remark_1
        pay_rem = self.cleaned_data.get('payment_remarks') or self.cleaned_data.get('remark_1') or ''
        if pay_rem:
            cd['payment_remarks'] = pay_rem
            cd['remark_1'] = pay_rem

        # Save dynamic custom fields configured by Admin
        for cf in getattr(self, 'dynamic_custom_fields', []):
            fname = f"dyn_{cf.name}"
            dval = self.cleaned_data.get(fname)
            if dval is not None and str(dval).strip() != "":
                if isinstance(dval, (datetime, timezone.datetime)):
                    cd[cf.name] = dval.isoformat()
                elif hasattr(dval, 'isoformat'):
                    cd[cf.name] = dval.isoformat()
                else:
                    cd[cf.name] = str(dval) if isinstance(dval, (int, float)) or hasattr(dval, 'quantize') else dval
            elif not is_existing_lead:
                cd.pop(cf.name, None)
                
        for field in date_time_fields:
            val = self.cleaned_data.get(field)
            if val:
                cd[field] = val.isoformat()
            elif not is_existing_lead:
                cd.pop(field, None)
                
        appo_status = str(self.cleaned_data.get('appointment_status') or '').strip()
        appo_status_upper = appo_status.upper()
        appo_date = self.cleaned_data.get('appo_booked_date')
        doc_name = self.cleaned_data.get('doctor')
        fu_date = self.cleaned_data.get('followup_date')
        fu_time = self.cleaned_data.get('followup_time')
        target_business = getattr(instance, 'hospital', None) or getattr(self.current_user, 'business', None) or getattr(self.current_user, 'hospital', None)
        
        # Check if Appointment is already Completed or doctor completed it
        from leads.models import Appointment, AppointmentStatus
        existing_apt = Appointment.objects.filter(lead=instance).order_by('-id').first() if instance.pk else None
        
        is_cancelled_or_not_interested = ("CANCEL" in appo_status_upper or "NOT INT" in appo_status_upper or "LOST" in appo_status_upper)
        
        # Follow Up Done should NEVER trigger completed/won/payment
        is_followup_done_stage = ("FOLLOW" in appo_status_upper and "DONE" in appo_status_upper)
        
        # Payment Done or OPD Done check
        is_payment_done_stage = ("PAYMENT" in appo_status_upper and "DONE" in appo_status_upper)
        is_opd_done_stage = ("OPD" in appo_status_upper and "DONE" in appo_status_upper)

        is_already_completed = (
            not is_cancelled_or_not_interested and
            ((existing_apt and existing_apt.status == AppointmentStatus.COMPLETED) or
            (not is_followup_done_stage and ('COMPLET' in appo_status_upper or is_payment_done_stage or is_opd_done_stage or 'VISIT' in appo_status_upper)))
        )

        # Check if Billing / Payment details are entered
        total_val = float(self.cleaned_data.get('total') or 0.0)
        opd_val = float(self.cleaned_data.get('opd_bill') or 0.0)
        pharm_val = float(self.cleaned_data.get('pharmacy_bill') or 0.0)
        ipd_val = float(self.cleaned_data.get('ipd_bill') or 0.0)
        inv_val = float(self.cleaned_data.get('investigation_bill') or 0.0)
        calc_sum = opd_val + pharm_val + ipd_val + inv_val
        has_payment = (total_val > 0) or (calc_sum > 0)

        is_booking_selected = ("BOOK" in appo_status_upper)
        is_reschedule_selected = ("RESCHEDULE" in appo_status_upper)
        is_followup_needed = (("FOLLOW" in appo_status_upper and not is_followup_done_stage) or "WAIT" in appo_status_upper)
        is_cancelled_or_not_interested = ("CANCEL" in appo_status_upper or "NOT INT" in appo_status_upper or "LOST" in appo_status_upper)

        # Automatically record interaction / call date
        today_date_iso = timezone.localdate().isoformat()
        cd['last_called_date'] = today_date_iso
        if getattr(self, 'current_user', None):
            cd['last_called_by'] = self.current_user.pk
            cd['last_called_by_name'] = self.current_user.get_full_name() or self.current_user.username

        cancel_reason_val = self.cleaned_data.get('cancellation_reason', '').strip()
        if cancel_reason_val:
            cd['cancellation_reason'] = cancel_reason_val

        # Multi-Bill & Payment History Tracker
        billing_action = self.data.get('billing_action', 'edit_last')
        billing_history = cd.get('billing_history', [])
        if not isinstance(billing_history, list):
            billing_history = []

        current_bill_item = {
            "opd_bill": str(self.cleaned_data.get('opd_bill') or '0'),
            "pharmacy_bill": str(self.cleaned_data.get('pharmacy_bill') or '0'),
            "ipd_bill": str(self.cleaned_data.get('ipd_bill') or '0'),
            "investigation_bill": str(self.cleaned_data.get('investigation_bill') or '0'),
            "total": str(self.cleaned_data.get('total') or calc_sum),
            "uhid_id_no": self.cleaned_data.get('uhid_id_no') or '',
            "ipd_no": self.cleaned_data.get('ipd_no') or '',
            "remark": self.cleaned_data.get('remark_1') or '',
            "date": timezone.now().strftime("%d-%m-%Y %H:%M"),
        }

        if has_payment:
            if billing_action == 'add_new':
                # Append new bill as a separate record in history
                billing_history.append(current_bill_item)
            else:
                # Edit last bill: replace or set last entry in billing_history
                if billing_history:
                    billing_history[-1] = current_bill_item
                else:
                    billing_history.append(current_bill_item)

            cd['billing_history'] = billing_history

            # Calculate grand total paid across all bills in history
            total_sum = sum(float(b.get('total') or 0) for b in billing_history if isinstance(b, dict))
            cd['total_paid'] = f"{total_sum:.2f}"
            cd['total'] = f"{total_sum:.2f}"
        elif billing_history:
            total_sum = sum(float(b.get('total') or 0) for b in billing_history if isinstance(b, dict))
            cd['total_paid'] = f"{total_sum:.2f}"

        if has_payment or is_already_completed:
            from leads.models import DealStatus, AdmissionStatus, LeadStage
            instance.deal_status = DealStatus.WON
            instance.deal_status = AdmissionStatus.WON
            cd['deal_status'] = 'Won (Payment Done)'
            cd['appointment_status'] = 'Payment Done'
            pd_stage = (
                LeadStage.objects.filter(hospital=target_business, name__iexact='Payment Done').first() or
                LeadStage.objects.filter(name__iexact='Payment Done').first()
            )
            if pd_stage:
                instance.stage = pd_stage

            # Payment Done leads should NOT show booking date as next_followup_date
            fu_date_input = self.cleaned_data.get('followup_date')
            if not fu_date_input:
                instance.next_followup_date = None
                instance.next_followup_time = None

            if existing_apt and existing_apt.status != AppointmentStatus.COMPLETED:
                existing_apt.status = AppointmentStatus.COMPLETED
                existing_apt.save(update_fields=['status'])

        # 1. Booking Status (Direct Appointment Booking or Rescheduled)
        elif is_reschedule_selected or is_booking_selected or (appo_date and doc_name and not is_cancelled_or_not_interested and not is_followup_needed and not has_payment):
            from leads.models import LeadStage
            cd['appointment_status'] = "Appointment Booking"
            booking_stage = LeadStage.objects.filter(hospital=target_business, name__iexact='Appointment Booking').first() or \
                            LeadStage.objects.filter(name__iexact='Appointment Booking').first() or \
                            LeadStage.objects.filter(name__iexact='Appointment - Confirmed').first() or \
                            LeadStage.objects.filter(name__iexact='Appointment Confirmed').first() or \
                            LeadStage.objects.filter(name__iexact='Booking Confirmed').first()
            if booking_stage:
                instance.stage = booking_stage
            
            # When booking/rescheduling an appointment, clean up follow-up dates so it doesn't create duplicate pending followups
            instance.next_followup_date = None
            instance.next_followup_time = None
            cd.pop('followup_date', None)
            cd.pop('followup_time', None)

        # 2. Cancelled / Not Interested Status -> Move strictly to Lost stage & DealStatus.LOST
        elif is_cancelled_or_not_interested:
            from leads.models import DealStatus, LeadStage
            instance.deal_status = DealStatus.LOST
            cd['deal_status'] = 'Lost'
            cd['appointment_status'] = appo_status or 'Cancelled'
            lost_stage = LeadStage.objects.filter(name__iexact='Lost').first() or \
                         LeadStage.objects.filter(name__iexact='Cancelled').first()
            if lost_stage:
                instance.stage = lost_stage

        # 3. Follow-up Needed Status
        elif is_followup_needed or fu_date:
            from leads.models import LeadStage
            if appo_status:
                cd['appointment_status'] = appo_status
            if fu_date:
                instance.next_followup_date = fu_date
                instance.next_followup_time = fu_time
            fu_stage = (
                LeadStage.objects.filter(hospital=target_business, name__iexact='Follow Up Pending').first() or
                LeadStage.objects.filter(hospital=target_business, name__iexact='Follow up').first() or
                LeadStage.objects.filter(name__iexact='Follow Up Pending').first() or
                LeadStage.objects.filter(name__iexact='Follow up').first() or
                LeadStage.objects.filter(name__iexact='Follow-up').first()
            )
            if fu_stage:
                instance.stage = fu_stage

        # 4. Follow Up Done Status (Mark follow-up done, DO NOT mark payment/won)
        elif is_followup_done_stage:
            from leads.models import LeadStage, DealStatus
            instance.deal_status = DealStatus.OPEN
            cd['deal_status'] = 'Open'
            cd['appointment_status'] = 'Follow Up Done'
            cd.pop('followup_date', None)
            cd.pop('followup_time', None)
            instance.next_followup_date = None
            instance.next_followup_time = None
            fu_done_stage = (
                LeadStage.objects.filter(hospital=target_business, name__iexact='Follow Up Done').first() or
                LeadStage.objects.filter(hospital=target_business, name__iexact='Follow Up - Completed').first() or
                LeadStage.objects.filter(name__iexact='Follow Up Done').first() or
                LeadStage.objects.filter(name__iexact='Follow Up - Completed').first()
            )
            if fu_done_stage:
                instance.stage = fu_done_stage

        elif appo_status:
            cd['appointment_status'] = appo_status

        # Sync Campaign foreign key if matching Campaign object exists
        camp_name = self.cleaned_data.get('campaign')
        if camp_name:
            from leads.models import Campaign
            camp_obj = Campaign.objects.filter(name__iexact=camp_name, is_active=True).first()
            if camp_obj:
                instance.campaign = camp_obj

        # Fallback stage resolution if not already set
        target_business = getattr(instance, 'hospital', None) or getattr(self.current_user, 'business', None) or getattr(self.current_user, 'hospital', None)
        has_stage = False
        try:
            has_stage = bool(getattr(instance, 'stage_id', None) or instance.stage)
        except Exception:
            has_stage = False

        if not has_stage:
            from leads.models import LeadStage
            appo_st_val = str(self.cleaned_data.get('appointment_status') or '').strip()
            resolved_stage = None
            if appo_st_val:
                resolved_stage = LeadStage.objects.filter(name__iexact=appo_st_val).first()
            if not resolved_stage and instance.assigned_to:
                resolved_stage = LeadStage.objects.filter(name__iexact='Assigned').first()
            if not resolved_stage:
                resolved_stage = (
                    LeadStage.objects.filter(hospital=target_business, name__iexact='Fresh').first()
                    or LeadStage.objects.filter(hospital=target_business, name__iexact='New').first()
                    or LeadStage.objects.filter(name__iexact='Fresh').first()
                    or LeadStage.objects.filter(name__iexact='New').first()
                    or LeadStage.objects.order_by("order", "id").first()
                )
            instance.stage = resolved_stage

        instance.custom_data = cd
        def _save_related():
            from followups.models import FollowUp, FollowUpStatus, FollowUpMode
            from notifications.models import Notification
            today_d = timezone.localdate()

            fu_done_rem = (self.data.get('followup_done_remark') or '').strip()
            fu_remark = self.cleaned_data.get('followup_remark') or fu_done_rem
            remark_text = fu_remark or self.cleaned_data.get('remark_1') or cancel_reason_val or cd.get('comments') or ''
            if not remark_text:
                remark_text = f"Updated lead status to {appo_status or instance.get_deal_status_display()}"

            # If Cancelled, Not Interested, Payment Done (Won), Follow Up Done, OR Appointment Booked/Rescheduled:
            # Complete existing pending follow-ups because the action has been taken
            if is_cancelled_or_not_interested or has_payment or is_already_completed or is_followup_done_stage or is_booking_selected or is_reschedule_selected:
                pending_fus = instance.followups.filter(
                    followup_status__in=[FollowUpStatus.PENDING, FollowUpStatus.RESCHEDULED]
                )
                if fu_done_rem:
                    for p_fu in pending_fus:
                        ex_c = (p_fu.comment or '').strip()
                        comp_note = f"[Completed by {getattr(self.current_user, 'username', 'User')} on {today_d.strftime('%d-%m-%Y')}]: {fu_done_rem}"
                        p_fu.comment = f"{ex_c}\n{comp_note}".strip() if ex_c else comp_note
                        p_fu.followup_status = FollowUpStatus.COMPLETED
                        p_fu.save(update_fields=['comment', 'followup_status'])
                else:
                    pending_fus.update(followup_status=FollowUpStatus.COMPLETED)

            # If a new follow-up date is scheduled (strictly when NOT in Follow Up Done, Payment Done, Completed, Appointment Booking or Rescheduled)
            if fu_date and not (has_payment or is_already_completed or is_followup_done_stage or is_booking_selected or is_reschedule_selected):
                # Mark previous pending follow-ups as COMPLETED since a new date is scheduled
                instance.followups.filter(
                    followup_status__in=[FollowUpStatus.PENDING, FollowUpStatus.RESCHEDULED]
                ).update(followup_status=FollowUpStatus.COMPLETED)

                # Create the scheduled pending follow-up in the follow-ups tab
                FollowUp.objects.create(
                    lead=instance,
                    followup_date=fu_date,
                    followup_time=fu_time,
                    followup_mode=FollowUpMode.CALL,
                    followup_status=FollowUpStatus.PENDING,
                    comment=remark_text,
                    next_followup_date=fu_date,
                    next_followup_time=fu_time,
                    created_by=getattr(self, 'current_user', None)
                )

                target_user = instance.assigned_to or getattr(self, 'current_user', None)
                if target_user:
                    time_str = f" at {fu_time.strftime('%I:%M %p')}" if fu_time else ""
                    person_label = "student" if getattr(instance, 'is_academy_industry', False) else "patient"
                    Notification.objects.create(
                        user=target_user,
                        title=f"Follow-up Scheduled: {instance.name}",
                        message=f"Follow-up scheduled for {person_label} {instance.name} on {fu_date}{time_str}. Mobile: {instance.mobile}",
                        link=f"/leads/{instance.pk}/"
                    )

            # 2. Appointment Booking -> Create / Update Appointment record with PENDING_APPROVAL for Doctor
            appo_date_val = self.cleaned_data.get('appo_booked_date')
            appo_time_val = self.cleaned_data.get('appointment_time')
            doc_name_val = self.cleaned_data.get('doctor')
            
            if isinstance(appo_time_val, str) and appo_time_val.strip():
                try:
                    from datetime import datetime
                    appo_time_val = datetime.strptime(appo_time_val.strip(), "%H:%M").time()
                except Exception:
                    pass

            if is_booking_selected or (appo_date_val and doc_name_val and not is_cancelled_or_not_interested):
                if appo_date_val and doc_name_val:
                    import re
                    from leads.models import Appointment, AppointmentStatus
                    
                    doc_user = None
                    clean_doc_name = re.sub(r'^(dr\.?|doctor)\s+', '', doc_name_val, flags=re.IGNORECASE).strip()
                    user_qs = User.objects.filter(role=User.Role.DOCTOR)
                    curr_biz = getattr(self.current_user, 'business', None) if getattr(self, 'current_user', None) else None
                    if curr_biz:
                        user_qs = user_qs.filter(hospital=curr_biz)
                        
                    for u in user_qs:
                        full_name = (u.get_full_name() or "").strip().lower()
                        u_clean = re.sub(r'^(dr\.?|doctor)\s+', '', full_name, flags=re.IGNORECASE).strip()
                        username = u.username.lower()
                        search_low = clean_doc_name.lower()
                        doc_raw_low = doc_name_val.lower()
                        if (search_low and (search_low in full_name or search_low in u_clean or search_low in username)) or \
                           (doc_raw_low and (doc_raw_low in full_name or doc_raw_low in username)):
                            doc_user = u
                            break
                        
                    # Handle Appointment Action: 'add_next' creates a fresh appointment; 'reschedule' modifies target appointment
                    appt_action = self.data.get('appointment_action', 'reschedule')
                    target_apt_id = self.data.get('target_appointment_id')

                    existing_apt = None
                    if target_apt_id:
                        existing_apt = Appointment.objects.filter(id=target_apt_id, lead=instance).first()
                    if not existing_apt and appt_action != 'add_next':
                        existing_apt = Appointment.objects.filter(lead=instance).order_by('-id').first()

                    prev_date = existing_apt.appointment_date if existing_apt else None
                    prev_time = existing_apt.appointment_time if existing_apt else None
                    was_rescheduled = False
                    
                    if appt_action != 'add_next' and existing_apt and existing_apt.status != AppointmentStatus.COMPLETED:
                        slot_is_same = (existing_apt.appointment_date == appo_date_val)
                        if appo_time_val and existing_apt.appointment_time:
                            slot_is_same = slot_is_same and (str(existing_apt.appointment_time)[:5] == str(appo_time_val)[:5])
                        if not slot_is_same:
                            was_rescheduled = True
                            existing_apt.is_rescheduled = True
                            existing_apt.rescheduled_from_date = prev_date
                            existing_apt.rescheduled_from_time = prev_time

                        existing_apt.hospital = getattr(instance, 'hospital', None)
                        existing_apt.doctor_name = doc_name_val
                        existing_apt.doctor_user = doc_user
                        existing_apt.appointment_date = appo_date_val
                        existing_apt.appointment_time = appo_time_val
                        existing_apt.status = AppointmentStatus.APPROVED
                        existing_apt.notes = self.cleaned_data.get('remark_1') or existing_apt.notes
                        existing_apt.save(update_fields=['hospital', 'doctor_name', 'doctor_user', 'appointment_date', 'appointment_time', 'status', 'notes', 'is_rescheduled', 'rescheduled_from_date', 'rescheduled_from_time'])
                    else:
                        # Add new appointment (e.g. Next Appointment / Review visit)
                        existing_apt = Appointment.objects.create(
                            lead=instance,
                            hospital=getattr(instance, 'hospital', None),
                            doctor_name=doc_name_val,
                            doctor_user=doc_user,
                            appointment_date=appo_date_val,
                            appointment_time=appo_time_val,
                            status=AppointmentStatus.APPROVED,
                            notes=self.cleaned_data.get('remark_1') or '',
                            created_by=getattr(self, 'current_user', None)
                        )

                    from followups.models import Activity, ActivityType
                    doc_display = doc_name_val if doc_name_val.lower().startswith('dr') else f"Dr. {doc_name_val}" if doc_name_val else "Doctor"
                    def _safe_fmt_time(t):
                        if not t:
                            return 'Slot not fixed'
                        if hasattr(t, 'strftime'):
                            return t.strftime('%I:%M %p')
                        try:
                            from datetime import datetime
                            return datetime.strptime(str(t).strip()[:5], '%H:%M').strftime('%I:%M %p')
                        except Exception:
                            return str(t)

                    time_str = _safe_fmt_time(existing_apt.appointment_time)
                    creator = getattr(self, 'current_user', None)

                    if was_rescheduled and prev_date:
                        prev_time_str = _safe_fmt_time(prev_time)
                        Activity.objects.create(
                            lead=instance,
                            created_by=creator,
                            activity_type=ActivityType.NOTE,
                            description=f"Appointment Rescheduled for {instance.name} with {doc_display} from {prev_date.strftime('%d %b %Y')} ({prev_time_str}) to {appo_date_val.strftime('%d %b %Y')} at {time_str}."
                        )
                    else:
                        Activity.objects.create(
                            lead=instance,
                            created_by=creator,
                            activity_type=ActivityType.NOTE,
                            description=f"Appointment Booked with {doc_display} for {appo_date_val.strftime('%d %b %Y')} at {time_str}."
                        )

                    # Notify Doctor about the new booked appointment
                    if doc_user and (not creator or doc_user != creator):
                        notif_title = "Appointment Rescheduled / Slot Changed" if was_rescheduled else "New Appointment Booked"
                        notif_msg = (
                            f"Appointment for patient {instance.name} rescheduled with {doc_display} from {prev_date.strftime('%d %b %Y')} to {appo_date_val.strftime('%d %b %Y')} at {time_str}."
                            if was_rescheduled and prev_date else
                            f"New appointment booked for patient {instance.name} on {appo_date_val.strftime('%d %b %Y')} at {time_str}."
                        )
                        Notification.objects.create(
                            user=doc_user,
                            title=notif_title,
                            message=notif_msg,
                            link="/dashboard/doctor/",
                        )

        old_save_m2m = getattr(self, 'save_m2m', None)
        def save_m2m():
            if old_save_m2m:
                old_save_m2m()
            _save_related()

        self.save_m2m = save_m2m

        if commit:
            instance.save()
            self.save_m2m()
            
        return instance
