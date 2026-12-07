"""人员录入表单。"""
from django import forms

from .models import Person


class PersonForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ["name", "employee_id", "photo"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input", "placeholder": "如：张三"}),
            "employee_id": forms.TextInput(attrs={"class": "form-input", "placeholder": "如：2024001"}),
            "photo": forms.FileInput(attrs={"class": "form-input", "accept": "image/*"}),
        }

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if not photo:
            raise forms.ValidationError("请上传一张本人正面照片用于提取人脸特征。")
        return photo
